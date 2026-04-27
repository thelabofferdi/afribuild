import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg

from app.core.config import settings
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


def _me_user_id(client, token: str) -> str:
    response = client.get("/v1/auth/me", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def _seed_telemetry_points(client, token: str) -> None:
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    response = client.post(
        "/v1/telemetry/gps/batch",
        headers={
            **auth_headers(token),
            "Idempotency-Key": "trip-map-match-idem-001",
        },
        json={
            "points": [
                {
                    "recorded_at": (now - timedelta(minutes=4)).isoformat(),
                    "lat": 6.3701,
                    "lng": 2.4301,
                    "speed_kph": 19.0,
                    "accuracy_m": 10.0,
                    "mode": "voiture",
                },
                {
                    "recorded_at": (now - timedelta(minutes=3)).isoformat(),
                    "lat": 6.3705,
                    "lng": 2.4305,
                    "speed_kph": 21.0,
                    "accuracy_m": 12.0,
                    "mode": "voiture",
                },
                {
                    "recorded_at": (now - timedelta(minutes=2)).isoformat(),
                    "lat": 6.3710,
                    "lng": 2.4310,
                    "speed_kph": 23.0,
                    "accuracy_m": 8.0,
                    "mode": "voiture",
                },
            ]
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["accepted_count"] == 3
    assert payload["rejected_count"] == 0


def _fetch_matched_rows_for_user(user_id: str) -> list[asyncpg.Record]:
    async def _fetch() -> list[asyncpg.Record]:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            return await conn.fetch(
                """
                SELECT m.segment_key, m.tile_key, m.match_confidence
                FROM gps_telemetry_matched_v1 m
                JOIN gps_telemetry_raw_v1 r ON r.id = m.raw_id
                WHERE r.user_id = $1::uuid
                ORDER BY r.recorded_at ASC
                """,
                uuid.UUID(user_id),
            )
        finally:
            await conn.close()

    return asyncio.run(_fetch())


def test_map_match_telemetry_v1_inserts_and_is_idempotent(client):
    register_user(client, email="trip-map-match@example.com", password="Password123")
    tokens = login_user(client, email="trip-map-match@example.com", password="Password123")
    access_token = tokens["access_token"]

    _enable_gps_consent(client, access_token)
    _seed_telemetry_points(client, access_token)
    user_id = _me_user_id(client, access_token)

    first = client.get("/v1/me/trips", headers=auth_headers(access_token), params={"limit": 20})
    assert first.status_code == 200, first.text
    rows_after_first = _fetch_matched_rows_for_user(user_id)
    assert len(rows_after_first) == 3

    second = client.get("/v1/me/trips", headers=auth_headers(access_token), params={"limit": 20})
    assert second.status_code == 200, second.text
    rows_after_second = _fetch_matched_rows_for_user(user_id)
    assert len(rows_after_second) == len(rows_after_first)

    for row in rows_after_second:
        assert str(row["segment_key"]).startswith("seg:")
        assert str(row["tile_key"]).startswith("tile:")
        confidence = float(row["match_confidence"])
        assert 0.25 <= confidence <= 0.99
