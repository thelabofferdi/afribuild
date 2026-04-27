import threading
from queue import Queue

import pytest
from starlette.websockets import WebSocketDisconnect

from app.models.user import UserRole
from tests.utils import auth_headers, create_user_in_db, login_user, register_user


def _create_and_publish_contribution(client, owner_token: str, moderator_token: str, *, category: str, lat: float, lng: float):
    created = client.post(
        "/v1/contributions",
        headers=auth_headers(owner_token),
        json={
            "title": "Feed WS contribution",
            "body": "Contribution body",
            "category": category,
            "lat": lat,
            "lng": lng,
            "media_refs": [],
        },
    )
    assert created.status_code == 201, created.text
    contribution_id = created.json()["data"]["id"]

    submitted = client.post(
        f"/v1/contributions/{contribution_id}/submit",
        headers=auth_headers(owner_token),
    )
    assert submitted.status_code == 202, submitted.text

    decision = client.post(
        "/v1/moderation/decisions",
        headers=auth_headers(moderator_token),
        json={
            "contribution_id": contribution_id,
            "decision": "approve",
            "reason_code": "feed_ws_test",
        },
    )
    assert decision.status_code == 200, decision.text
    return contribution_id


def test_feed_viewport_ws_receives_new_published_contribution_in_viewport(client, monkeypatch):
    register_user(client, email="feed-ws-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="feed-ws-owner@example.com", password="Password123")

    moderator_email = "feed-ws-mod@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    import app.api.v1.routes.feed as feed_routes

    monkeypatch.setattr(feed_routes.settings, "ALERTS_WS_POLL_INTERVAL_SECONDS", 0.05)

    old_contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=6.371,
        lng=2.431,
    )

    queue: Queue[dict] = Queue()
    with client.websocket_connect("/v1/feed/viewport/ws?min_lat=6.3&max_lat=6.5&min_lng=2.3&max_lng=2.5") as ws:
        receiver = threading.Thread(target=lambda: queue.put(ws.receive_json()), daemon=True)
        receiver.start()

        new_contribution_id = _create_and_publish_contribution(
            client,
            owner_tokens["access_token"],
            moderator_tokens["access_token"],
            category="transport",
            lat=6.372,
            lng=2.432,
        )

        message = queue.get(timeout=4)
        ids = [item["id"] for item in message["items"]]
        assert message["type"] == "feed_updates"
        assert new_contribution_id in ids
        assert old_contribution_id not in ids


def test_feed_viewport_ws_applies_category_filter(client, monkeypatch):
    register_user(client, email="feed-ws-owner2@example.com", password="Password123")
    owner_tokens = login_user(client, email="feed-ws-owner2@example.com", password="Password123")

    moderator_email = "feed-ws-mod2@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    import app.api.v1.routes.feed as feed_routes

    monkeypatch.setattr(feed_routes.settings, "ALERTS_WS_POLL_INTERVAL_SECONDS", 0.05)

    queue: Queue[dict] = Queue()
    with client.websocket_connect(
        "/v1/feed/viewport/ws?min_lat=6.3&max_lat=6.5&min_lng=2.3&max_lng=2.5&category=incident"
    ) as ws:
        receiver = threading.Thread(target=lambda: queue.put(ws.receive_json()), daemon=True)
        receiver.start()

        _create_and_publish_contribution(
            client,
            owner_tokens["access_token"],
            moderator_tokens["access_token"],
            category="transport",
            lat=6.373,
            lng=2.433,
        )
        incident_contribution_id = _create_and_publish_contribution(
            client,
            owner_tokens["access_token"],
            moderator_tokens["access_token"],
            category="incident",
            lat=6.374,
            lng=2.434,
        )

        message = queue.get(timeout=4)
        assert message["type"] == "feed_updates"
        assert all(item["category"] == "incident" for item in message["items"])
        assert any(item["id"] == incident_contribution_id for item in message["items"])


def test_feed_viewport_ws_rejects_invalid_bounds(client):
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/v1/feed/viewport/ws?min_lat=6.6&max_lat=6.5&min_lng=2.3&max_lng=2.5"):
            pass

    assert exc.value.code == 4400
