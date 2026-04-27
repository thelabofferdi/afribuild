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
            "title": "Guest WS alert candidate",
            "body": "Road condition update",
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
            "reason_code": "public_alerts_ws_test",
        },
    )
    assert decision.status_code == 200, decision.text
    return contribution_id


def test_public_alerts_websocket_receives_published_event(client, monkeypatch):
    register_user(client, email="public-ws-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="public-ws-owner@example.com", password="Password123")

    moderator_email = "public-ws-mod@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    import app.api.v1.routes.alerts as alerts_routes

    monkeypatch.setattr(alerts_routes.settings, "ALERTS_WS_POLL_INTERVAL_SECONDS", 0.05)

    queue: Queue[dict] = Queue()
    with client.websocket_connect("/v1/alerts/public/ws") as ws:
        receiver = threading.Thread(target=lambda: queue.put(ws.receive_json()), daemon=True)
        receiver.start()

        contribution_id = _create_and_publish_contribution(
            client,
            owner_tokens["access_token"],
            moderator_tokens["access_token"],
            category="transport",
            lat=6.371,
            lng=2.431,
        )

        message = queue.get(timeout=4)
        assert message["type"] == "public_alerts"
        assert any(item["contribution_id"] == contribution_id for item in message["items"])


def test_public_alerts_websocket_applies_category_filter(client, monkeypatch):
    register_user(client, email="public-ws-owner2@example.com", password="Password123")
    owner_tokens = login_user(client, email="public-ws-owner2@example.com", password="Password123")

    moderator_email = "public-ws-mod2@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    import app.api.v1.routes.alerts as alerts_routes

    monkeypatch.setattr(alerts_routes.settings, "ALERTS_WS_POLL_INTERVAL_SECONDS", 0.05)

    queue: Queue[dict] = Queue()
    with client.websocket_connect("/v1/alerts/public/ws?category=incident") as ws:
        receiver = threading.Thread(target=lambda: queue.put(ws.receive_json()), daemon=True)
        receiver.start()

        incident_contribution_id = _create_and_publish_contribution(
            client,
            owner_tokens["access_token"],
            moderator_tokens["access_token"],
            category="incident",
            lat=6.373,
            lng=2.433,
        )

        message = queue.get(timeout=4)
        assert message["type"] == "public_alerts"
        assert all(item["category"] == "incident" for item in message["items"])
        assert any(item["contribution_id"] == incident_contribution_id for item in message["items"])


def test_public_alerts_websocket_rejects_invalid_geo_params(client):
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/v1/alerts/public/ws?lat=6.37"):
            pass

    assert exc.value.code == 4400
