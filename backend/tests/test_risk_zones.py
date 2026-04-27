import asyncio
import time
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg

from app.core.config import settings
from app.core.responses import ErrorCode


def _seed_risk_zone_data() -> None:
    async def _seed() -> None:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        try:
            # Incidents concentrated in tile 6.37/2.43
            for severity in ("high", "high", "medium"):
                await conn.execute(
                    """
                    INSERT INTO incident_events (
                        id, contribution_id, source, category, severity, lat, lng, event_at, payload, created_at
                    ) VALUES ($1, NULL, 'contribution', 'incident', $2, $3, $4, $5, '{}'::json, timezone('utc', now()))
                    """,
                    uuid.uuid4(),
                    severity,
                    6.371,
                    2.431,
                    now - timedelta(minutes=30),
                )

            # One lower-risk incident in another tile
            await conn.execute(
                """
                INSERT INTO incident_events (
                    id, contribution_id, source, category, severity, lat, lng, event_at, payload, created_at
                ) VALUES ($1, NULL, 'contribution', 'transport', 'low', $2, $3, $4, '{}'::json, timezone('utc', now()))
                """,
                uuid.uuid4(),
                6.379,
                2.439,
                now - timedelta(minutes=25),
            )

            # Congested segment for high-risk tile
            await conn.execute(
                """
                INSERT INTO segment_speed_observations (
                    id, segment_key, bucket_start, mode, segment_lat, segment_lng,
                    sample_count, avg_speed_kph, p50_speed_kph, p95_speed_kph, source_count, created_at
                ) VALUES ($1, $2, $3, 'voiture', $4, $5, 6, 11.5, 11.2, 14.0, 1, timezone('utc', now()))
                """,
                uuid.uuid4(),
                "seg:6.37:2.43",
                now - timedelta(minutes=15),
                6.371,
                2.431,
            )

            # Faster segment for lower-risk tile
            await conn.execute(
                """
                INSERT INTO segment_speed_observations (
                    id, segment_key, bucket_start, mode, segment_lat, segment_lng,
                    sample_count, avg_speed_kph, p50_speed_kph, p95_speed_kph, source_count, created_at
                ) VALUES ($1, $2, $3, 'voiture', $4, $5, 6, 35.0, 34.2, 40.1, 1, timezone('utc', now()))
                """,
                uuid.uuid4(),
                "seg:6.38:2.44",
                now - timedelta(minutes=15),
                6.379,
                2.439,
            )

            # Weather buckets by tile
            await conn.execute(
                """
                INSERT INTO weather_buckets (
                    id, bucket_start, bucket_end, tile_key, source, precipitation_mm,
                    temperature_c, wind_speed_kph, quality_flag, payload, created_at
                ) VALUES ($1, $2, $3, $4, 'open_meteo', 8.0, 27.5, 12.0, 'ok', '{}'::json, timezone('utc', now()))
                """,
                uuid.uuid4(),
                now - timedelta(hours=1),
                now,
                "tile:6.37:2.43",
            )
            await conn.execute(
                """
                INSERT INTO weather_buckets (
                    id, bucket_start, bucket_end, tile_key, source, precipitation_mm,
                    temperature_c, wind_speed_kph, quality_flag, payload, created_at
                ) VALUES ($1, $2, $3, $4, 'open_meteo', 0.2, 28.1, 9.0, 'ok', '{}'::json, timezone('utc', now()))
                """,
                uuid.uuid4(),
                now - timedelta(hours=1),
                now,
                "tile:6.38:2.44",
            )
        finally:
            await conn.close()

    asyncio.run(_seed())


def test_risk_zones_returns_scored_items_and_cache(client):
    _seed_risk_zone_data()

    params = {
        "min_lat": 6.35,
        "max_lat": 6.40,
        "min_lng": 2.42,
        "max_lng": 2.45,
        "since_hours": 24,
        "mode": "voiture",
        "limit": 10,
    }

    first = client.get("/v1/risk/zones", params=params)
    assert first.status_code == 200, first.text
    first_payload = first.json()["data"]
    assert first_payload["items"]
    assert first_payload["meta"]["cached"] is False

    top = first_payload["items"][0]
    assert top["risk_level"] in {"low", "medium", "high"}
    assert 0.0 <= top["risk_score"] <= 1.0
    assert {
        "incident_count",
        "incident_density_score",
        "precipitation_mm",
        "rain_score",
        "avg_speed_kph",
        "speed_drop_ratio",
        "congestion_score",
    }.issubset(top["factors"].keys())

    started = time.perf_counter()
    second = client.get("/v1/risk/zones", params=params)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    assert second.status_code == 200, second.text
    second_payload = second.json()["data"]
    assert second_payload["meta"]["cached"] is True
    assert elapsed_ms < 300.0


def test_risk_zones_invalid_bbox_returns_validation_error(client):
    response = client.get(
        "/v1/risk/zones",
        params={
            "min_lat": 6.5,
            "max_lat": 6.4,
            "min_lng": 2.4,
            "max_lng": 2.5,
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR
