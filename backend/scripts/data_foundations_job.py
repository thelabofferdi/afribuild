#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

import httpx
from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.user import User
from app.services.open_data_catalog_service import fetch_open_data_catalog
from app.services.osm_import import COTONOU_BBOX, run_import as run_osm_import
from app.services.traffic_data_service import (
    COTONOU_CENTER_LAT,
    COTONOU_CENTER_LNG,
    DEFAULT_DATA_QUALITY_THRESHOLDS,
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
from app.services.trip_service import build_trip_sessions_v1, map_match_telemetry_v1


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_id_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _open_data_manifest(bbox: str) -> dict:
    return {
        "generated_at": _iso_now(),
        "bbox": bbox,
        "sources": {
            "osm": {
                "provider": "overpass",
                "attribution": "© OpenStreetMap contributors (ODbL)",
                "status": "configured",
            },
            "sentinel_1_2": {
                "provider": "copernicus_stac",
                "endpoint": "https://earth-search.aws.element84.com/v1",
                "status": "manifest-only",
            },
            "chirps_gpm": {
                "provider": "open_meteo_fallback",
                "status": "configured",
            },
            "dem_srtm_alos": {
                "provider": "copernicus_dem_stac",
                "status": "manifest-only",
            },
            "ghsl_worldcover": {
                "provider": "worldcover_stac",
                "status": "manifest-only",
            },
        },
    }


async def _ensure_seed_user(db) -> uuid.UUID:
    seed_email = "seed-data-foundations@example.com"
    existing = (
        await db.execute(
            select(User).where(User.email == seed_email)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing.id

    user = User(
        id=uuid.uuid4(),
        email=seed_email,
        phone=None,
        hashed_password="seed-not-for-login",
        consent_given=True,
    )
    db.add(user)
    await db.commit()
    return user.id


async def _fetch_open_meteo_weather(*, hours: int) -> list[dict]:
    start = datetime.now(timezone.utc) - timedelta(hours=max(1, hours))
    end = datetime.now(timezone.utc)
    start_iso = start.strftime("%Y-%m-%dT%H:%M")
    end_iso = end.strftime("%Y-%m-%dT%H:%M")

    params = {
        "latitude": f"{COTONOU_CENTER_LAT:.6f}",
        "longitude": f"{COTONOU_CENTER_LNG:.6f}",
        "hourly": "precipitation,temperature_2m,wind_speed_10m",
        "timezone": "UTC",
        "start_hour": start_iso,
        "end_hour": end_iso,
    }

    timeout = httpx.Timeout(12.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
        response.raise_for_status()
        payload = response.json()

    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    precipitation = hourly.get("precipitation") or []
    temperature = hourly.get("temperature_2m") or []
    wind_speed = hourly.get("wind_speed_10m") or []

    rows: list[dict] = []
    tile_key = tile_key_from_point(COTONOU_CENTER_LAT, COTONOU_CENTER_LNG)
    for idx, value in enumerate(times):
        bucket_start = datetime.fromisoformat(str(value)).replace(tzinfo=timezone.utc)
        rows.append(
            {
                "bucket_start": bucket_start,
                "bucket_end": bucket_start + timedelta(hours=1),
                "tile_key": tile_key,
                "source": "open_meteo",
                "precipitation_mm": precipitation[idx] if idx < len(precipitation) else None,
                "temperature_c": temperature[idx] if idx < len(temperature) else None,
                "wind_speed_kph": wind_speed[idx] if idx < len(wind_speed) else None,
                "quality_flag": "ok",
                "payload": None,
            }
        )

    return rows


def _synthetic_weather(*, hours: int) -> list[dict]:
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    tile_key = tile_key_from_point(COTONOU_CENTER_LAT, COTONOU_CENTER_LNG)

    rows: list[dict] = []
    for i in range(max(1, hours)):
        start = now - timedelta(hours=(hours - i))
        rows.append(
            {
                "bucket_start": start,
                "bucket_end": start + timedelta(hours=1),
                "tile_key": tile_key,
                "source": "synthetic_weather",
                "precipitation_mm": round((i % 5) * 0.7, 3),
                "temperature_c": 26.0 + ((i % 6) * 0.8),
                "wind_speed_kph": 10.0 + ((i % 4) * 1.2),
                "quality_flag": "synthetic",
                "payload": {"synthetic": True, "idx": i},
            }
        )
    return rows


async def run_pipeline(args: argparse.Namespace) -> int:
    artifact_dir = Path(args.artifact_dir).expanduser().resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = artifact_dir / "open_data_manifest.json"
    catalog_path = artifact_dir / "open_data_catalog.json"
    quality_path = artifact_dir / "quality_report.json"
    quality_snapshot_path = Path(args.quality_snapshot_out).expanduser().resolve()
    quality_snapshot_path.parent.mkdir(parents=True, exist_ok=True)

    quality_thresholds: dict[str, float | int] = {
        "min_gps_traces_raw": int(args.min_gps_traces_raw),
        "min_weather_buckets": int(args.min_weather_buckets),
        "min_training_dataset_v2_rows": int(args.min_training_dataset_v2_rows),
        "min_gps_match_rate": float(args.min_gps_match_rate),
        "min_telemetry_match_rate": float(args.min_telemetry_match_rate),
        "min_v2_valid_points_ratio": float(args.min_v2_valid_points_ratio),
        "min_v2_hour_coverage_ratio": float(args.min_v2_hour_coverage_ratio),
        "min_v2_day_coverage_ratio": float(args.min_v2_day_coverage_ratio),
        "max_gps_missing_speed_ratio": float(args.max_gps_missing_speed_ratio),
    }

    manifest = _open_data_manifest(args.bbox)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print("[step] Refresh open data catalog (Sentinel/DEM/WorldCover)")
    catalog = await fetch_open_data_catalog(
        bbox=args.bbox,
        lookback_days=args.open_data_lookback_days,
        timeout_seconds=args.open_data_timeout_seconds,
    )
    catalog_path.write_text(json.dumps(catalog, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if args.with_osm:
        print(f"[step] OSM import for bbox={args.bbox}")
        await run_osm_import(args.bbox)
    else:
        print("[info] OSM import skipped (--with-osm not provided)")

    gps_rows = generate_demo_gps_traces(points=args.seed_gps_points)

    try:
        weather_rows = await _fetch_open_meteo_weather(hours=args.weather_hours)
        weather_source = "open_meteo"
    except Exception as exc:
        print(f"[warn] open-meteo fetch failed, using synthetic weather: {exc}")
        weather_rows = _synthetic_weather(hours=args.weather_hours)
        weather_source = "synthetic_weather"

    async with AsyncSessionLocal() as db:
        seed_user_id = await _ensure_seed_user(db)

        print(f"[step] Ingest GPS traces ({len(gps_rows)} rows)")
        inserted_gps = await ingest_gps_traces(db, gps_rows)

        print(f"[step] Ingest consented telemetry ({len(gps_rows)} rows)")
        inserted_telemetry = await ingest_gps_telemetry_v1(
            db,
            user_id=seed_user_id,
            traces=gps_rows,
            idempotency_prefix=f"seed-{args.run_id}",
        )

        print(f"[step] Ingest weather buckets ({len(weather_rows)} rows from {weather_source})")
        inserted_weather = await ingest_weather_buckets(db, weather_rows)

        print("[step] Map-match recent GPS traces")
        matched = await map_match_recent_raw_traces(db, limit=max(500, args.seed_gps_points * 2))

        print("[step] Map-match consented telemetry")
        telemetry_matched = await map_match_telemetry_v1(db, limit=max(500, args.seed_gps_points * 2))

        print("[step] Build trip sessions from telemetry")
        trips_build = await build_trip_sessions_v1(
            db,
            lookback_hours=args.lookback_hours,
            gap_minutes=args.trip_gap_minutes,
            min_points=args.trip_min_points,
            user_id=seed_user_id,
        )

        print("[step] Backfill incident events from published contributions")
        incident_rows = await backfill_incident_events(db, lookback_days=args.incident_lookback_days)

        print("[step] Build segment speed observations")
        segment_rows = await build_segment_speed_observations(
            db,
            lookback_hours=args.lookback_hours,
            bucket_minutes=args.bucket_minutes,
            min_sample_count=args.min_sample_count,
        )

        print("[step] Build training dataset v1")
        dataset_rows = await build_training_dataset_v1(
            db,
            lookback_hours=args.lookback_hours,
            feature_version=args.feature_version_v1,
        )

        print("[step] Build training dataset v2")
        dataset_rows_v2 = await build_training_dataset_v2(
            db,
            lookback_hours=args.lookback_hours,
            feature_version=args.feature_version_v2,
        )

        report = await compute_data_quality_report(db)

    gate_result = evaluate_data_quality_gates(report, thresholds=quality_thresholds)

    quality_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    quality_snapshot = {
        "generated_at": _iso_now(),
        "run_id": args.run_id,
        "thresholds_used": gate_result["thresholds_used"],
        "gate_result": {
            "pass": gate_result["pass"],
            "failures": gate_result["failures"],
            "evaluated_at": gate_result["evaluated_at"],
        },
        "quality_report": report,
        "pipeline": {
            "params": {
                "bbox": args.bbox,
                "seed_gps_points": args.seed_gps_points,
                "weather_hours": args.weather_hours,
                "lookback_hours": args.lookback_hours,
                "incident_lookback_days": args.incident_lookback_days,
                "bucket_minutes": args.bucket_minutes,
                "min_sample_count": args.min_sample_count,
                "trip_gap_minutes": args.trip_gap_minutes,
                "trip_min_points": args.trip_min_points,
                "feature_version_v1": args.feature_version_v1,
                "feature_version_v2": args.feature_version_v2,
                "open_data_lookback_days": args.open_data_lookback_days,
                "open_data_timeout_seconds": args.open_data_timeout_seconds,
                "with_osm": bool(args.with_osm),
                "strict": bool(args.strict),
            },
            "outputs": {
                "quality_report_path": str(quality_path),
                "quality_snapshot_path": str(quality_snapshot_path),
                "manifest_path": str(manifest_path),
                "open_data_catalog_path": str(catalog_path),
                "weather_source": weather_source,
                "gps_inserted": inserted_gps,
                "gps_telemetry_inserted": inserted_telemetry,
                "weather_upserted": inserted_weather,
                "gps_matched": matched,
                "gps_telemetry_matched": telemetry_matched,
                "trip_sessions_created": trips_build["trips_created"],
                "trip_points_inserted": trips_build["points_inserted"],
                "incidents_upserted": incident_rows,
                "segment_observations_upserted": segment_rows,
                "training_rows_upserted_v1": dataset_rows,
                "training_rows_upserted_v2": dataset_rows_v2,
            },
        },
    }
    quality_snapshot_path.write_text(
        json.dumps(quality_snapshot, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print("[result] data foundations pipeline complete")
    print(
        json.dumps(
            {
                "gps_inserted": inserted_gps,
                "gps_telemetry_inserted": inserted_telemetry,
                "weather_upserted": inserted_weather,
                "gps_matched": matched,
                "gps_telemetry_matched": telemetry_matched,
                "trip_sessions_created": trips_build["trips_created"],
                "trip_points_inserted": trips_build["points_inserted"],
                "incidents_upserted": incident_rows,
                "segment_observations_upserted": segment_rows,
                "training_rows_upserted_v1": dataset_rows,
                "training_rows_upserted_v2": dataset_rows_v2,
                "quality_status": report["status"],
                "quality_gate_pass": gate_result["pass"],
                "quality_report": str(quality_path),
                "quality_snapshot": str(quality_snapshot_path),
                "manifest": str(manifest_path),
                "open_data_catalog": str(catalog_path),
            },
            indent=2,
            sort_keys=True,
        )
    )

    if args.strict and not gate_result["pass"]:
        print("[error] quality gates failed in strict mode")
        return 2

    if args.strict and report["status"] != "ok":
        print("[error] quality report status is degraded in strict mode")
        return 2

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run data foundations pipeline for Cotonou")
    parser.add_argument("--bbox", default=COTONOU_BBOX, help="bbox south,west,north,east for OSM import")
    parser.add_argument("--with-osm", action="store_true", help="enable OSM import via Overpass")
    parser.add_argument("--seed-gps-points", type=int, default=320, help="synthetic GPS points to ingest")
    parser.add_argument("--weather-hours", type=int, default=72, help="weather history hours")
    parser.add_argument("--lookback-hours", type=int, default=168, help="hours to build features from")
    parser.add_argument("--incident-lookback-days", type=int, default=45, help="published contribution lookback")
    parser.add_argument("--bucket-minutes", type=int, default=15, help="segment speed aggregation bucket")
    parser.add_argument("--min-sample-count", type=int, default=2, help="minimum points per segment bucket")
    parser.add_argument("--trip-gap-minutes", type=int, default=20, help="trip split gap in minutes")
    parser.add_argument("--trip-min-points", type=int, default=2, help="minimum points required per trip")
    parser.add_argument("--feature-version-v1", default="v1", help="feature dataset v1 version")
    parser.add_argument("--feature-version-v2", default="v2", help="feature dataset v2 version")
    parser.add_argument("--open-data-lookback-days", type=int, default=30, help="STAC catalog lookback days")
    parser.add_argument("--open-data-timeout-seconds", type=float, default=12.0, help="STAC request timeout")
    parser.add_argument("--artifact-dir", default=".artifacts/data_foundations", help="artifact output directory")
    parser.add_argument("--run-id", default=_run_id_now(), help="stable run identifier for retries")
    parser.add_argument(
        "--quality-snapshot-out",
        default=None,
        help="quality snapshot JSON output path (defaults to <artifact-dir>/quality_snapshot.json)",
    )
    parser.add_argument(
        "--min-gps-traces-raw",
        type=int,
        default=int(DEFAULT_DATA_QUALITY_THRESHOLDS["min_gps_traces_raw"]),
        help="minimum gps_traces_raw table rows",
    )
    parser.add_argument(
        "--min-weather-buckets",
        type=int,
        default=int(DEFAULT_DATA_QUALITY_THRESHOLDS["min_weather_buckets"]),
        help="minimum weather_buckets table rows",
    )
    parser.add_argument(
        "--min-training-dataset-v2-rows",
        type=int,
        default=int(DEFAULT_DATA_QUALITY_THRESHOLDS["min_training_dataset_v2_rows"]),
        help="minimum training dataset v2 rows",
    )
    parser.add_argument(
        "--min-gps-match-rate",
        type=float,
        default=float(DEFAULT_DATA_QUALITY_THRESHOLDS["min_gps_match_rate"]),
        help="minimum GPS trace match rate",
    )
    parser.add_argument(
        "--min-telemetry-match-rate",
        type=float,
        default=float(DEFAULT_DATA_QUALITY_THRESHOLDS["min_telemetry_match_rate"]),
        help="minimum telemetry match rate",
    )
    parser.add_argument(
        "--min-v2-valid-points-ratio",
        type=float,
        default=float(DEFAULT_DATA_QUALITY_THRESHOLDS["min_v2_valid_points_ratio"]),
        help="minimum v2 valid trip points ratio",
    )
    parser.add_argument(
        "--min-v2-hour-coverage-ratio",
        type=float,
        default=float(DEFAULT_DATA_QUALITY_THRESHOLDS["min_v2_hour_coverage_ratio"]),
        help="minimum v2 hour coverage ratio",
    )
    parser.add_argument(
        "--min-v2-day-coverage-ratio",
        type=float,
        default=float(DEFAULT_DATA_QUALITY_THRESHOLDS["min_v2_day_coverage_ratio"]),
        help="minimum v2 day coverage ratio",
    )
    parser.add_argument(
        "--max-gps-missing-speed-ratio",
        type=float,
        default=float(DEFAULT_DATA_QUALITY_THRESHOLDS["max_gps_missing_speed_ratio"]),
        help="maximum GPS missing speed ratio",
    )
    parser.add_argument("--strict", action="store_true", help="exit non-zero when quality report is degraded")
    args = parser.parse_args()
    if args.quality_snapshot_out is None:
        args.quality_snapshot_out = str(
            Path(args.artifact_dir).expanduser().resolve() / "quality_snapshot.json"
        )
    return args


def main() -> int:
    args = parse_args()
    return asyncio.run(run_pipeline(args))


if __name__ == "__main__":
    raise SystemExit(main())
