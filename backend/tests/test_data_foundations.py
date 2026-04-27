import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg
from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.traffic import IncidentEvent, TrafficTrainingDatasetV1, TrafficTrainingDatasetV2
from app.services.trip_service import build_trip_sessions_v1, map_match_telemetry_v1
from app.services.traffic_data_service import (
    backfill_incident_events,
    build_segment_speed_observations,
    build_training_dataset_v1,
    build_training_dataset_v2,
    compute_data_quality_report,
    evaluate_data_quality_gates,
    generate_demo_gps_traces,
    ingest_gps_telemetry_v1,
    ingest_gps_traces,
    ingest_weather_buckets,
    map_match_recent_raw_traces,
    tile_key_from_point,
)
from tests.utils import create_user_in_db


def _insert_published_contribution_with_location(*, author_id: str, lat: float, lng: float) -> str:
    async def _insert() -> str:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        contribution_id = uuid.uuid4()
        try:
            await conn.execute(
                """
                INSERT INTO contributions (
                    id,
                    author_id,
                    title,
                    body,
                    category,
                    status,
                    lat,
                    lng,
                    media_refs,
                    policy_score,
                    spam_risk,
                    quality_score,
                    idempotency_key,
                    created_at,
                    updated_at,
                    published_at
                ) VALUES (
                    $1,
                    $2,
                    $3,
                    $4,
                    $5,
                    $6::contributionstatus,
                    $7,
                    $8,
                    $9::text[],
                    NULL,
                    NULL,
                    NULL,
                    NULL,
                    timezone('utc', now()),
                    timezone('utc', now()),
                    timezone('utc', now())
                )
                """,
                contribution_id,
                uuid.UUID(author_id),
                "Traffic incident seed",
                "Published for incident backfill",
                "incident",
                "published",
                lat,
                lng,
                [],
            )
        finally:
            await conn.close()
        return str(contribution_id)

    return asyncio.run(_insert())


def test_data_foundations_ingest_and_dataset_pipeline():
    user_id = create_user_in_db(email="data-found-v2-user@example.com", password="Password123")

    async def _run() -> None:
        traces = generate_demo_gps_traces(points=48)
        now_hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        tile_key = tile_key_from_point(6.37, 2.43)
        weather_rows = [
            {
                "bucket_start": now_hour - timedelta(hours=2),
                "bucket_end": now_hour - timedelta(hours=1),
                "tile_key": tile_key,
                "source": "test_weather",
                "precipitation_mm": 1.1,
                "temperature_c": 27.0,
                "wind_speed_kph": 11.0,
                "quality_flag": "ok",
                "payload": {"test": True},
            },
            {
                "bucket_start": now_hour - timedelta(hours=1),
                "bucket_end": now_hour,
                "tile_key": tile_key,
                "source": "test_weather",
                "precipitation_mm": 0.2,
                "temperature_c": 28.0,
                "wind_speed_kph": 8.5,
                "quality_flag": "ok",
                "payload": {"test": True},
            },
        ]

        async with AsyncSessionLocal() as db:
            inserted_once = await ingest_gps_traces(db, traces)
            inserted_twice = await ingest_gps_traces(db, traces)
            assert inserted_once > 0
            assert inserted_twice == 0

            inserted_telemetry = await ingest_gps_telemetry_v1(
                db,
                user_id=uuid.UUID(user_id),
                traces=traces,
                idempotency_prefix="test-data-foundations-v2",
            )
            assert inserted_telemetry > 0

            telemetry_matched = await map_match_telemetry_v1(db, limit=2000)
            assert telemetry_matched >= inserted_telemetry

            trips = await build_trip_sessions_v1(
                db,
                lookback_hours=24,
                gap_minutes=20,
                min_points=2,
                user_id=uuid.UUID(user_id),
            )
            assert trips["trips_created"] > 0
            assert trips["points_inserted"] > 0

            weather_upserted = await ingest_weather_buckets(db, weather_rows)
            assert weather_upserted == len(weather_rows)

            matched = await map_match_recent_raw_traces(db)
            assert matched >= inserted_once

            segment_rows = await build_segment_speed_observations(
                db,
                lookback_hours=24,
                bucket_minutes=15,
                min_sample_count=1,
            )
            assert segment_rows > 0

            dataset_rows = await build_training_dataset_v1(
                db,
                lookback_hours=24,
                feature_version="v1",
            )
            assert dataset_rows > 0

            dataset_rows_v2 = await build_training_dataset_v2(
                db,
                lookback_hours=24,
                feature_version="v2",
            )
            assert dataset_rows_v2 > 0

            report = await compute_data_quality_report(db)
            assert report["status"] in {"ok", "degraded"}
            assert report["tables"]["gps_traces_raw"] > 0
            assert report["tables"]["traffic_training_dataset_v1"] > 0
            assert report["tables"]["traffic_training_dataset_v2"] > 0
            assert report["quality"]["v2"]["rows"] > 0
            assert "training_dataset_v2_empty" not in report["warnings"]

    asyncio.run(_run())


def test_data_foundations_backfill_incident_events_from_contributions():
    author_id = create_user_in_db(email="incident-seed@example.com", password="Password123")
    contribution_id = _insert_published_contribution_with_location(author_id=author_id, lat=6.371, lng=2.431)

    async def _run() -> None:
        async with AsyncSessionLocal() as db:
            upserted = await backfill_incident_events(db, lookback_days=3)
            assert upserted >= 1

            count = int(
                (
                    await db.execute(
                        select(func.count())
                        .select_from(IncidentEvent)
                        .where(IncidentEvent.contribution_id == uuid.UUID(contribution_id))
                    )
                ).scalar_one()
                or 0
            )
            assert count == 1

    asyncio.run(_run())


def test_data_foundations_training_dataset_is_upserted_not_duplicated():
    async def _run() -> None:
        traces = generate_demo_gps_traces(points=24)
        async with AsyncSessionLocal() as db:
            await ingest_gps_traces(db, traces)
            await map_match_recent_raw_traces(db)
            await build_segment_speed_observations(db, lookback_hours=24, min_sample_count=1)

            first = await build_training_dataset_v1(db, lookback_hours=24, feature_version="v1")
            second = await build_training_dataset_v1(db, lookback_hours=24, feature_version="v1")
            assert first > 0
            assert second > 0

            total_rows = int(
                (
                    await db.execute(select(func.count()).select_from(TrafficTrainingDatasetV1))
                ).scalar_one()
                or 0
            )
            assert total_rows <= first

            total_rows_v2 = int(
                (
                    await db.execute(select(func.count()).select_from(TrafficTrainingDatasetV2))
                ).scalar_one()
                or 0
            )
            assert total_rows_v2 >= 0

    asyncio.run(_run())


def test_evaluate_data_quality_gates_passes_with_synthetic_report():
    report = {
        "tables": {
            "gps_traces_raw": 500,
            "weather_buckets": 48,
            "traffic_training_dataset_v2": 200,
        },
        "quality": {
            "gps_match_rate": 0.95,
            "gps_missing_speed_ratio": 0.02,
            "v2": {
                "rows": 200,
                "match_rate": 0.9,
                "valid_points_ratio": 0.97,
                "hour_coverage_ratio": 0.85,
                "day_coverage_ratio": 0.7,
            },
        },
    }

    gate_result = evaluate_data_quality_gates(
        report,
        thresholds={
            "min_gps_traces_raw": 100,
            "min_weather_buckets": 12,
            "min_training_dataset_v2_rows": 50,
            "min_gps_match_rate": 0.8,
            "min_telemetry_match_rate": 0.8,
            "min_v2_valid_points_ratio": 0.8,
            "min_v2_hour_coverage_ratio": 0.5,
            "min_v2_day_coverage_ratio": 0.4,
            "max_gps_missing_speed_ratio": 0.1,
        },
    )

    assert gate_result["pass"] is True
    assert gate_result["failures"] == []


def test_evaluate_data_quality_gates_fails_with_impossible_thresholds():
    report = {
        "tables": {
            "gps_traces_raw": 10,
            "weather_buckets": 2,
            "traffic_training_dataset_v2": 1,
        },
        "quality": {
            "gps_match_rate": 0.1,
            "gps_missing_speed_ratio": 0.9,
            "v2": {
                "rows": 1,
                "match_rate": 0.1,
                "valid_points_ratio": 0.1,
                "hour_coverage_ratio": 0.1,
                "day_coverage_ratio": 0.1,
            },
        },
    }

    gate_result = evaluate_data_quality_gates(
        report,
        thresholds={
            "min_gps_traces_raw": 1_000_000,
            "min_weather_buckets": 1_000_000,
            "min_training_dataset_v2_rows": 1_000_000,
            "min_gps_match_rate": 0.999,
            "min_telemetry_match_rate": 0.999,
            "min_v2_valid_points_ratio": 0.999,
            "min_v2_hour_coverage_ratio": 0.999,
            "min_v2_day_coverage_ratio": 0.999,
            "max_gps_missing_speed_ratio": -1.0,
        },
    )

    assert gate_result["pass"] is False
    failed_gates = {item["gate"] for item in gate_result["failures"]}
    assert "min_gps_traces_raw" in failed_gates
    assert "min_training_dataset_v2_rows" in failed_gates
    assert "max_gps_missing_speed_ratio" in failed_gates
