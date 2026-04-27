from datetime import datetime, timedelta, timezone

from app.core.responses import ErrorCode
from tests.utils import auth_headers, login_user, register_user


def _assert_missing_auth_rejected(response):
    assert response.status_code == 401, response.text
    body = response.json()
    if isinstance(body, dict) and body.get("error"):
        assert body["error"]["code"] in {"UNAUTHORIZED", "FORBIDDEN"}
    else:
        assert body["detail"] == "Not authenticated"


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


def _seed_trip_points(client, token: str, *, idempotency_key: str) -> None:
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    response = client.post(
        "/v1/telemetry/gps/batch",
        headers={
            **auth_headers(token),
            "Idempotency-Key": idempotency_key,
        },
        json={
            "points": [
                {
                    "recorded_at": (now - timedelta(minutes=8)).isoformat(),
                    "lat": 6.3701,
                    "lng": 2.4301,
                    "speed_kph": 22.0,
                    "accuracy_m": 8.0,
                    "mode": "voiture",
                },
                {
                    "recorded_at": (now - timedelta(minutes=7)).isoformat(),
                    "lat": 6.3703,
                    "lng": 2.4303,
                    "speed_kph": 20.0,
                    "accuracy_m": 10.0,
                    "mode": "voiture",
                },
                {
                    "recorded_at": (now - timedelta(minutes=6)).isoformat(),
                    "lat": 6.3705,
                    "lng": 2.4305,
                    "speed_kph": 18.0,
                    "accuracy_m": 11.0,
                    "mode": "voiture",
                },
            ]
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["accepted_count"] == 3


def test_me_map_traces_returns_private_geojson(client):
    register_user(client, email="me-map-traces@example.com", password="Password123")
    tokens = login_user(client, email="me-map-traces@example.com", password="Password123")
    access_token = tokens["access_token"]

    _enable_gps_consent(client, access_token)
    _seed_trip_points(client, access_token, idempotency_key="me-map-traces-idem-001")

    refresh = client.get("/v1/me/trips", headers=auth_headers(access_token))
    assert refresh.status_code == 200, refresh.text

    response = client.get(
        "/v1/me/map/traces",
        headers=auth_headers(access_token),
        params={
            "min_lat": 6.30,
            "max_lat": 6.50,
            "min_lng": 2.30,
            "max_lng": 2.50,
            "limit": 3000,
        },
    )
    assert response.status_code == 200, response.text

    payload = response.json()["data"]
    assert payload["type"] == "FeatureCollection"
    assert payload["count"] >= 1
    assert payload["features"]

    feature = payload["features"][0]
    assert feature["type"] == "Feature"
    assert feature["geometry"]["type"] == "LineString"
    assert feature["geometry"]["coordinates"]

    props = feature["properties"]
    assert {"trip_id", "mode", "start_at", "end_at", "point_count", "distance_m", "stops_count", "points"}.issubset(
        props.keys()
    )
    assert props["points"]
    point = props["points"][0]
    assert {"seq", "recorded_at", "raw", "snapped", "speed_kph", "accuracy_m", "match_confidence", "segment_key", "tile_key", "bucket_start"}.issubset(
        point.keys()
    )


def test_me_map_traces_requires_auth(client):
    response = client.get("/v1/me/map/traces")
    _assert_missing_auth_rejected(response)


def test_me_map_traces_rejects_invalid_bbox_pairs(client):
    register_user(client, email="me-map-traces-bbox@example.com", password="Password123")
    tokens = login_user(client, email="me-map-traces-bbox@example.com", password="Password123")

    response = client.get(
        "/v1/me/map/traces",
        headers=auth_headers(tokens["access_token"]),
        params={"min_lat": 6.3},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR
