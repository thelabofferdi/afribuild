from datetime import datetime, timedelta, timezone

from app.core.responses import ErrorCode
from app.models.user import UserRole
from tests.utils import auth_headers, create_user_in_db, login_user, register_user


def _create_and_publish_contribution(client, owner_token: str, moderator_token: str, *, category: str, lat: float, lng: float):
    created = client.post(
        "/v1/contributions",
        headers=auth_headers(owner_token),
        json={
            "title": "Public bbox alert candidate",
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
            "reason_code": "public_alerts_bbox_test",
        },
    )
    assert decision.status_code == 200, decision.text
    return contribution_id


def test_public_alerts_bbox_guest_returns_only_in_bounds_events(client):
    register_user(client, email="public-bbox-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="public-bbox-owner@example.com", password="Password123")

    moderator_email = "public-bbox-mod@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    in_bounds_contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=6.371,
        lng=2.431,
    )
    out_of_bounds_contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=7.1,
        lng=2.431,
    )

    response = client.get(
        "/v1/alerts/public/bbox",
        params={
            "min_lat": 6.36,
            "max_lat": 6.38,
            "min_lng": 2.42,
            "max_lng": 2.44,
        },
    )
    assert response.status_code == 200, response.text

    payload = response.json()["data"]
    items = payload["items"]
    assert items
    assert all(6.36 <= item["lat"] <= 6.38 for item in items)
    assert all(2.42 <= item["lng"] <= 2.44 for item in items)

    contribution_ids = {item["contribution_id"] for item in items}
    assert in_bounds_contribution_id in contribution_ids
    assert out_of_bounds_contribution_id not in contribution_ids
    assert payload["meta"]["total_count"] >= len(items)


def test_public_alerts_bbox_category_and_severity_filters_work(client):
    register_user(client, email="public-bbox-owner2@example.com", password="Password123")
    owner_tokens = login_user(client, email="public-bbox-owner2@example.com", password="Password123")

    moderator_email = "public-bbox-mod2@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    incident_contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="incident",
        lat=6.372,
        lng=2.432,
    )
    transport_contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=6.373,
        lng=2.433,
    )

    response = client.get(
        "/v1/alerts/public/bbox",
        params={
            "min_lat": 6.36,
            "max_lat": 6.38,
            "min_lng": 2.42,
            "max_lng": 2.44,
            "category": "incident",
            "severity": "info",
        },
    )
    assert response.status_code == 200, response.text

    items = response.json()["data"]["items"]
    assert items
    assert all(item["category"] == "incident" for item in items)
    assert all(item["severity"] == "info" for item in items)

    contribution_ids = {item["contribution_id"] for item in items}
    assert incident_contribution_id in contribution_ids
    assert transport_contribution_id not in contribution_ids


def test_public_alerts_bbox_since_filter_works(client):
    register_user(client, email="public-bbox-owner3@example.com", password="Password123")
    owner_tokens = login_user(client, email="public-bbox-owner3@example.com", password="Password123")

    moderator_email = "public-bbox-mod3@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    contribution_id = _create_and_publish_contribution(
        client,
        owner_tokens["access_token"],
        moderator_tokens["access_token"],
        category="transport",
        lat=6.374,
        lng=2.434,
    )

    future_since = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    response_future = client.get(
        "/v1/alerts/public/bbox",
        params={
            "min_lat": 6.36,
            "max_lat": 6.38,
            "min_lng": 2.42,
            "max_lng": 2.44,
            "since": future_since,
        },
    )
    assert response_future.status_code == 200, response_future.text
    payload_future = response_future.json()["data"]
    assert payload_future["items"] == []
    assert payload_future["meta"]["total_count"] == 0

    past_since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    response_past = client.get(
        "/v1/alerts/public/bbox",
        params={
            "min_lat": 6.36,
            "max_lat": 6.38,
            "min_lng": 2.42,
            "max_lng": 2.44,
            "since": past_since,
        },
    )
    assert response_past.status_code == 200, response_past.text

    items = response_past.json()["data"]["items"]
    assert any(item["contribution_id"] == contribution_id for item in items)


def test_public_alerts_bbox_invalid_bbox_and_invalid_since_return_validation_error(client):
    invalid_bbox = client.get(
        "/v1/alerts/public/bbox",
        params={
            "min_lat": 6.5,
            "max_lat": 6.4,
            "min_lng": 2.4,
            "max_lng": 2.5,
        },
    )
    assert invalid_bbox.status_code == 422, invalid_bbox.text
    assert invalid_bbox.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR

    invalid_since = client.get(
        "/v1/alerts/public/bbox",
        params={
            "min_lat": 6.36,
            "max_lat": 6.38,
            "min_lng": 2.42,
            "max_lng": 2.44,
            "since": "not-a-date",
        },
    )
    assert invalid_since.status_code == 422, invalid_since.text
    assert invalid_since.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR
