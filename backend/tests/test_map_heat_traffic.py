import time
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


def _set_privacy_modes(client, token: str, *, private_enabled: bool, public_enabled: bool) -> None:
    response = client.post(
        "/v1/privacy/modes",
        headers=auth_headers(token),
        json={
            "private_tracking_enabled": private_enabled,
            "public_contribution_enabled": public_enabled,
            "consent_version": "v2.0",
            "source": "privacy_center",
        },
    )
    assert response.status_code == 200, response.text


def _seed_public_trip_points(client, token: str, *, idempotency_key: str) -> None:
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    quarter_start = now.replace(minute=(now.minute // 15) * 15)
    base = quarter_start - timedelta(minutes=5)

    points = []
    for idx in range(10):
        points.append(
            {
                "recorded_at": (base + timedelta(seconds=idx * 20)).isoformat(),
                "lat": 6.3702 + (idx * 0.00005),
                "lng": 2.4302 + (idx * 0.00005),
                "speed_kph": 18.0 + idx,
                "accuracy_m": 9.0,
                "mode": "voiture",
            }
        )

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
    assert payload["accepted_count"] == 10
    assert payload["rejected_count"] == 0


def test_map_heat_traffic_enforces_k_anonymity_window_and_cache(client):
    register_user(client, email="map-heat-user@example.com", password="Password123")
    tokens = login_user(client, email="map-heat-user@example.com", password="Password123")
    access_token = tokens["access_token"]

    _enable_gps_consent(client, access_token)
    _seed_public_trip_points(client, access_token, idempotency_key="map-heat-idem-001")

    refresh = client.get("/v1/me/trips", headers=auth_headers(access_token))
    assert refresh.status_code == 200, refresh.text
    assert refresh.json()["data"]["items"]

    params = {
        "min_lat": 6.30,
        "max_lat": 6.50,
        "min_lng": 2.30,
        "max_lng": 2.50,
        "since_hours": 24,
        "window_minutes": 1,
        "mode": "voiture",
        "limit": 100,
    }

    first = client.get("/v1/map/heat/traffic", params=params)
    assert first.status_code == 200, first.text
    payload = first.json()["data"]
    assert {"items", "meta"}.issubset(payload.keys())
    assert payload["meta"]["cached"] is False
    assert payload["meta"]["inputs"]["window_minutes"] == 15
    assert payload["meta"]["inputs"]["k_anonymity"] == 5
    assert payload["meta"]["inputs"]["min_contributors"] == 1

    assert payload["items"]
    item = payload["items"][0]
    assert {
        "tile_key",
        "segment_key",
        "window_start",
        "window_minutes",
        "mode",
        "point_count",
        "contributor_count",
        "avg_speed_kph",
        "intensity",
        "center_lat",
        "center_lng",
    }.issubset(item.keys())
    assert item["window_minutes"] == 15
    assert item["point_count"] >= 5
    assert item["contributor_count"] >= 1

    # Public payload must remain aggregated (no individual points).
    assert "raw_lat" not in item
    assert "raw_lng" not in item
    assert "snapped_lat" not in item
    assert "snapped_lng" not in item

    started = time.perf_counter()
    second = client.get("/v1/map/heat/traffic", params=params)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert second.status_code == 200, second.text
    second_payload = second.json()["data"]
    assert second_payload["meta"]["cached"] is True
    assert elapsed_ms < 300.0


def test_map_heat_traffic_invalid_bbox_returns_validation_error(client):
    response = client.get(
        "/v1/map/heat/traffic",
        params={
            "min_lat": 6.5,
            "max_lat": 6.4,
            "min_lng": 2.3,
            "max_lng": 2.5,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR


def test_map_heat_traffic_respects_public_contribution_mode(client):
    register_user(client, email="map-heat-consent-gating@example.com", password="Password123")
    tokens = login_user(client, email="map-heat-consent-gating@example.com", password="Password123")
    access_token = tokens["access_token"]

    _set_privacy_modes(
        client,
        access_token,
        private_enabled=True,
        public_enabled=False,
    )
    _seed_public_trip_points(client, access_token, idempotency_key="map-heat-public-mode-idem-001")

    refresh = client.get("/v1/me/trips", headers=auth_headers(access_token))
    assert refresh.status_code == 200, refresh.text

    params = {
        "min_lat": 6.30,
        "max_lat": 6.50,
        "min_lng": 2.30,
        "max_lng": 2.50,
        "since_hours": 24,
        "window_minutes": 15,
        "mode": "voiture",
        "limit": 100,
    }
    hidden = client.get("/v1/map/heat/traffic", params=params)
    assert hidden.status_code == 200, hidden.text
    hidden_payload = hidden.json()["data"]
    assert hidden_payload["items"] == []

    _set_privacy_modes(
        client,
        access_token,
        private_enabled=True,
        public_enabled=True,
    )
    refresh_again = client.get("/v1/me/trips", headers=auth_headers(access_token))
    assert refresh_again.status_code == 200, refresh_again.text

    visible = client.get("/v1/map/heat/traffic", params={**params, "limit": 99})
    assert visible.status_code == 200, visible.text
    visible_payload = visible.json()["data"]
    assert visible_payload["items"]
