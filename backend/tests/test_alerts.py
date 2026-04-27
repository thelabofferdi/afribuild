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
            "title": "Alert candidate",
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
            "reason_code": "alert_test",
        },
    )
    assert decision.status_code == 200, decision.text
    return contribution_id


def test_alerts_polling_returns_relevant_published_event(client):
    register_user(client, email="alerts-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="alerts-owner@example.com", password="Password123")

    register_user(client, email="alerts-subscriber@example.com", password="Password123")
    subscriber_tokens = login_user(client, email="alerts-subscriber@example.com", password="Password123")

    moderator_email = "alerts-mod@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    sub_response = client.post(
        "/v1/alerts/subscriptions",
        headers=auth_headers(subscriber_tokens["access_token"]),
        json={
            "center_lat": 6.37,
            "center_lng": 2.43,
            "radius_m": 5000,
            "categories": ["transport"],
            "transport_mode": "voiture",
        },
    )
    assert sub_response.status_code == 200, sub_response.text

    contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=6.371,
        lng=2.431,
    )

    alerts_response = client.get(
        "/v1/alerts",
        headers=auth_headers(subscriber_tokens["access_token"]),
    )
    assert alerts_response.status_code == 200, alerts_response.text
    items = alerts_response.json()["data"]["items"]
    assert any(item["contribution_id"] == contribution_id for item in items)
    assert any(item["source"] in {"contribution.published", "moderation.decision"} for item in items)


def test_alerts_polling_filters_out_of_scope_events(client):
    register_user(client, email="alerts-owner2@example.com", password="Password123")
    owner_tokens = login_user(client, email="alerts-owner2@example.com", password="Password123")

    register_user(client, email="alerts-subscriber2@example.com", password="Password123")
    subscriber_tokens = login_user(client, email="alerts-subscriber2@example.com", password="Password123")

    moderator_email = "alerts-mod2@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    sub_response = client.post(
        "/v1/alerts/subscriptions",
        headers=auth_headers(subscriber_tokens["access_token"]),
        json={
            "center_lat": 6.37,
            "center_lng": 2.43,
            "radius_m": 1000,
            "categories": ["incident"],
            "transport_mode": "pieton",
        },
    )
    assert sub_response.status_code == 200, sub_response.text

    _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=6.50,
        lng=2.60,
    )

    alerts_response = client.get(
        "/v1/alerts",
        headers=auth_headers(subscriber_tokens["access_token"]),
    )
    assert alerts_response.status_code == 200, alerts_response.text
    assert alerts_response.json()["data"]["items"] == []


def test_alerts_websocket_receives_event_for_subscription(client, monkeypatch):
    register_user(client, email="alerts-owner3@example.com", password="Password123")
    owner_tokens = login_user(client, email="alerts-owner3@example.com", password="Password123")

    register_user(client, email="alerts-subscriber3@example.com", password="Password123")
    subscriber_tokens = login_user(client, email="alerts-subscriber3@example.com", password="Password123")

    moderator_email = "alerts-mod3@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    sub_response = client.post(
        "/v1/alerts/subscriptions",
        headers=auth_headers(subscriber_tokens["access_token"]),
        json={
            "center_lat": 6.37,
            "center_lng": 2.43,
            "radius_m": 5000,
            "categories": ["transport"],
            "transport_mode": "moto",
        },
    )
    assert sub_response.status_code == 200, sub_response.text

    import app.api.v1.routes.alerts as alerts_routes

    monkeypatch.setattr(alerts_routes.settings, "ALERTS_WS_POLL_INTERVAL_SECONDS", 0.05)

    queue: Queue[dict] = Queue()
    with client.websocket_connect(f"/v1/alerts/ws?token={subscriber_tokens['access_token']}") as ws:
        receiver = threading.Thread(target=lambda: queue.put(ws.receive_json()), daemon=True)
        receiver.start()

        contribution_id = _create_and_publish_contribution(
            client,
            owner_tokens["access_token"],
            moderator_tokens["access_token"],
            category="transport",
            lat=6.372,
            lng=2.432,
        )

        message = queue.get(timeout=4)
        assert message["type"] == "alerts"
        assert any(item["contribution_id"] == contribution_id for item in message["items"])


def test_alerts_websocket_rejects_missing_token(client):
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/v1/alerts/ws"):
            pass

    assert exc.value.code == 4401


def test_alerts_websocket_rejects_invalid_token(client):
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/v1/alerts/ws?token=invalid-token"):
            pass

    assert exc.value.code == 4401
