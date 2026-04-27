from datetime import datetime, timedelta, timezone

from app.core.responses import ErrorCode
from tests.utils import auth_headers, login_user, register_user


def _enable_gps_consent(client, token: str) -> None:
    response = client.post(
        "/v1/privacy/consent/gps",
        headers=auth_headers(token),
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert response.status_code == 200, response.text


def _ingest_points(client, token: str, *, idempotency_key: str, points: list[dict]) -> None:
    response = client.post(
        "/v1/telemetry/gps/batch",
        headers={
            **auth_headers(token),
            "Idempotency-Key": idempotency_key,
        },
        json={"points": points},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["accepted_count"] == len(points)
    assert payload["rejected_count"] == 0


def test_me_trips_list_detail_points_and_cursor(client):
    register_user(client, email="trips-user@example.com", password="Password123")
    tokens = login_user(client, email="trips-user@example.com", password="Password123")
    access_token = tokens["access_token"]

    _enable_gps_consent(client, access_token)

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    _ingest_points(
        client,
        access_token,
        idempotency_key="trips-idem-001",
        points=[
            {
                "recorded_at": (now - timedelta(minutes=80)).isoformat(),
                "lat": 6.3701,
                "lng": 2.4301,
                "speed_kph": 22.0,
                "accuracy_m": 9.0,
                "mode": "voiture",
            },
            {
                "recorded_at": (now - timedelta(minutes=79)).isoformat(),
                "lat": 6.3703,
                "lng": 2.4303,
                "speed_kph": 20.0,
                "accuracy_m": 10.0,
                "mode": "voiture",
            },
            {
                "recorded_at": (now - timedelta(minutes=20)).isoformat(),
                "lat": 6.3712,
                "lng": 2.4312,
                "speed_kph": 18.0,
                "accuracy_m": 11.0,
                "mode": "voiture",
            },
            {
                "recorded_at": (now - timedelta(minutes=19)).isoformat(),
                "lat": 6.3714,
                "lng": 2.4314,
                "speed_kph": 17.0,
                "accuracy_m": 12.0,
                "mode": "voiture",
            },
        ],
    )

    page_1 = client.get(
        "/v1/me/trips",
        headers=auth_headers(access_token),
        params={"limit": 1},
    )
    assert page_1.status_code == 200, page_1.text
    payload_1 = page_1.json()["data"]
    assert len(payload_1["items"]) == 1
    assert payload_1["meta"]["next_cursor"]

    trip_id = payload_1["items"][0]["trip_id"]

    page_2 = client.get(
        "/v1/me/trips",
        headers=auth_headers(access_token),
        params={"limit": 1, "cursor": payload_1["meta"]["next_cursor"]},
    )
    assert page_2.status_code == 200, page_2.text
    payload_2 = page_2.json()["data"]
    assert payload_2["items"]
    assert payload_2["items"][0]["trip_id"] != trip_id

    detail = client.get(f"/v1/me/trips/{trip_id}", headers=auth_headers(access_token))
    assert detail.status_code == 200, detail.text
    detail_payload = detail.json()["data"]
    assert detail_payload["trip_id"] == trip_id
    assert detail_payload["point_count"] >= 2

    points = client.get(
        f"/v1/me/trips/{trip_id}/points",
        headers=auth_headers(access_token),
        params={"limit": 5000},
    )
    assert points.status_code == 200, points.text
    points_payload = points.json()["data"]
    assert points_payload["meta"]["count"] >= 2
    seqs = [item["seq"] for item in points_payload["items"]]
    assert seqs == sorted(seqs)


def test_me_trips_enforces_ownership(client):
    register_user(client, email="trips-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="trips-owner@example.com", password="Password123")
    owner_access_token = owner_tokens["access_token"]
    _enable_gps_consent(client, owner_access_token)

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    _ingest_points(
        client,
        owner_access_token,
        idempotency_key="trips-idem-ownership-001",
        points=[
            {
                "recorded_at": (now - timedelta(minutes=5)).isoformat(),
                "lat": 6.3720,
                "lng": 2.4320,
                "speed_kph": 19.0,
                "accuracy_m": 8.0,
                "mode": "voiture",
            },
            {
                "recorded_at": (now - timedelta(minutes=4)).isoformat(),
                "lat": 6.3722,
                "lng": 2.4322,
                "speed_kph": 20.0,
                "accuracy_m": 8.0,
                "mode": "voiture",
            },
        ],
    )

    owner_trips = client.get("/v1/me/trips", headers=auth_headers(owner_access_token))
    assert owner_trips.status_code == 200, owner_trips.text
    owner_items = owner_trips.json()["data"]["items"]
    assert owner_items
    owner_trip_id = owner_items[0]["trip_id"]

    register_user(client, email="trips-other@example.com", password="Password123")
    other_tokens = login_user(client, email="trips-other@example.com", password="Password123")
    other_access_token = other_tokens["access_token"]

    forbidden = client.get(f"/v1/me/trips/{owner_trip_id}", headers=auth_headers(other_access_token))
    assert forbidden.status_code == 403, forbidden.text
    assert forbidden.json()["error"]["code"] == ErrorCode.FORBIDDEN
