from datetime import datetime, timezone

import app.main as main_app
import app.services.routing_service as routing_service

from app.models.user import UserRole
from tests.utils import (
    auth_headers,
    create_published_contribution,
    create_user_in_db,
    login_user,
    register_user,
)


def _create_and_publish_contribution(
    client,
    owner_token: str,
    moderator_token: str,
    *,
    category: str,
    lat: float,
    lng: float,
):
    created = client.post(
        "/v1/contributions",
        headers=auth_headers(owner_token),
        json={
            "title": "Guest alerts candidate",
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
            "reason_code": "guest_alerts_test",
        },
    )
    assert decision.status_code == 200, decision.text
    return contribution_id


def test_feed_is_accessible_without_auth(client):
    author_id = create_user_in_db(email="guest-feed-author@example.com", password="Password123")
    created_id = create_published_contribution(
        author_id=author_id,
        title="Guest feed item",
        category="transport",
        published_at=datetime.now(timezone.utc),
    )

    response = client.get("/v1/feed", params={"limit": 10})
    assert response.status_code == 200, response.text

    items = response.json()["data"]["items"]
    assert any(item["id"] == created_id for item in items)


def test_routing_compute_is_accessible_without_auth(client, monkeypatch):
    async def fake_get_cached(cache_key: str):
        return None

    async def fake_set_cached(cache_key: str, payload: dict):
        return None

    async def fake_signals(db, origin, destination):
        return []

    async def fake_fetch(origin, destination, mode, alternatives):
        return [
            {
                "provider": "osrm",
                "geometry": [[2.43, 6.37], [2.50, 6.45]],
                "distance_m": 9800.0,
                "duration_s": 820.0,
            }
        ]

    monkeypatch.setattr(routing_service, "_get_cached_response", fake_get_cached)
    monkeypatch.setattr(routing_service, "_set_cached_response", fake_set_cached)
    monkeypatch.setattr(routing_service, "_load_recent_signals", fake_signals)
    monkeypatch.setattr(routing_service, "_fetch_provider_routes", fake_fetch)

    response = client.post(
        "/v1/routing/compute",
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "voiture",
            "options": {"alternatives": 1},
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["alternatives"][0]["provider"] == "osrm"


def test_public_alerts_are_accessible_without_auth(client):
    register_user(client, email="guest-alerts-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="guest-alerts-owner@example.com", password="Password123")

    moderator_email = "guest-alerts-moderator@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=6.371,
        lng=2.431,
    )

    response = client.get("/v1/alerts/public")
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert any(item["contribution_id"] == contribution_id for item in items)


def test_alert_subscriptions_list_and_deactivate_flow(client):
    register_user(client, email="alerts-subscriptions@example.com", password="Password123")
    tokens = login_user(client, email="alerts-subscriptions@example.com", password="Password123")

    create_response = client.post(
        "/v1/alerts/subscriptions",
        headers=auth_headers(tokens["access_token"]),
        json={
            "center_lat": 6.37,
            "center_lng": 2.43,
            "radius_m": 5000,
            "categories": ["transport"],
            "transport_mode": "voiture",
        },
    )
    assert create_response.status_code == 200, create_response.text
    subscription_id = create_response.json()["data"]["id"]

    list_active = client.get(
        "/v1/alerts/subscriptions",
        headers=auth_headers(tokens["access_token"]),
    )
    assert list_active.status_code == 200, list_active.text
    assert len(list_active.json()["data"]["items"]) == 1

    deactivate = client.delete(
        f"/v1/alerts/subscriptions/{subscription_id}",
        headers=auth_headers(tokens["access_token"]),
    )
    assert deactivate.status_code == 200, deactivate.text
    assert deactivate.json()["data"]["is_active"] is False

    list_after = client.get(
        "/v1/alerts/subscriptions",
        headers=auth_headers(tokens["access_token"]),
    )
    assert list_after.status_code == 200, list_after.text
    assert list_after.json()["data"]["items"] == []

    list_with_inactive = client.get(
        "/v1/alerts/subscriptions",
        params={"include_inactive": "true"},
        headers=auth_headers(tokens["access_token"]),
    )
    assert list_with_inactive.status_code == 200, list_with_inactive.text
    assert len(list_with_inactive.json()["data"]["items"]) == 1


def test_contributions_mine_lists_owned_items_with_cursor(client):
    register_user(client, email="mine-owner@example.com", password="Password123")
    tokens = login_user(client, email="mine-owner@example.com", password="Password123")

    for idx in range(2):
        created = client.post(
            "/v1/contributions",
            headers=auth_headers(tokens["access_token"]),
            json={
                "title": f"My draft {idx}",
                "body": "Owned contribution",
                "category": "transport",
                "media_refs": [],
            },
        )
        assert created.status_code == 201, created.text

    page_1 = client.get(
        "/v1/contributions/mine",
        params={"limit": 1},
        headers=auth_headers(tokens["access_token"]),
    )
    assert page_1.status_code == 200, page_1.text
    payload_1 = page_1.json()["data"]
    assert len(payload_1["items"]) == 1
    cursor = payload_1["meta"]["next_cursor"]
    assert cursor

    page_2 = client.get(
        "/v1/contributions/mine",
        params={"limit": 1, "cursor": cursor},
        headers=auth_headers(tokens["access_token"]),
    )
    assert page_2.status_code == 200, page_2.text
    payload_2 = page_2.json()["data"]
    assert len(payload_2["items"]) == 1

    ids = {payload_1["items"][0]["id"], payload_2["items"][0]["id"]}
    assert len(ids) == 2


def test_liveness_readiness_and_feature_catalog(client, monkeypatch):
    live_response = client.get("/live")
    assert live_response.status_code == 200, live_response.text
    assert live_response.json()["status"] == "alive"

    async def fake_health_ok() -> dict:
        return {"status": "ok", "checks": {"database": "up", "redis": "up"}}

    async def fake_health_degraded() -> dict:
        return {"status": "degraded", "checks": {"database": "up", "redis": "down"}}

    monkeypatch.setattr(main_app, "get_health_status", fake_health_ok)
    ready_ok = client.get("/ready")
    assert ready_ok.status_code == 200, ready_ok.text

    monkeypatch.setattr(main_app, "get_health_status", fake_health_degraded)
    ready_not_ok = client.get("/ready")
    assert ready_not_ok.status_code == 503, ready_not_ok.text

    catalog = client.get("/v1/features")
    assert catalog.status_code == 200, catalog.text
    payload = catalog.json()["data"]
    assert "guest" in payload
    assert "authenticated" in payload
    assert "GET /v1/feed" in payload["guest"]["read"]
    assert "GET /v1/feed/viewport" in payload["guest"]["read"]
    assert "WS /v1/feed/viewport/ws" in payload["guest"]["read"]
    assert "GET /v1/contributions/public/{id}" in payload["guest"]["read"]
    assert "GET /v1/alerts/public/bbox" in payload["guest"]["read"]
    assert "POST /v1/routing/compute" in payload["guest"]["actions"]
    assert "WS /v1/alerts/public/ws" in payload["guest"]["read"]
