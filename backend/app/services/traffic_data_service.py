from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import math
from statistics import median
from typing import Any
import uuid

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contribution import Contribution, ContributionStatus
from app.models.privacy import (
    GpsTelemetryMatchedV1,
    GpsTelemetryRawV1,
    TripPointV1,
    TripSessionV1,
)
from app.models.traffic import (
    GeoContextCacheV1,
    GpsTraceMatched,
    GpsTraceRaw,
    IncidentEvent,
    SegmentSpeedObservation,
    TrafficTrainingDatasetV1,
    TrafficTrainingDatasetV2,
    WeatherBucket,
)


COTONOU_CENTER_LAT = 6.37
COTONOU_CENTER_LNG = 2.43

DEFAULT_DATA_QUALITY_THRESHOLDS: dict[str, float | int] = {
    "min_gps_traces_raw": 200,
    "min_weather_buckets": 24,
    "min_training_dataset_v2_rows": 50,
    "min_gps_match_rate": 0.85,
    "min_telemetry_match_rate": 0.80,
    "min_v2_valid_points_ratio": 0.95,
    "min_v2_hour_coverage_ratio": 0.20,
    "min_v2_day_coverage_ratio": 0.14,
    "max_gps_missing_speed_ratio": 0.20,
}


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def bucket_start(value: datetime, bucket_minutes: int = 15) -> datetime:
    ts = ensure_utc(value)
    minute = (ts.minute // bucket_minutes) * bucket_minutes
    return ts.replace(minute=minute, second=0, microsecond=0)


def hour_bucket(value: datetime) -> datetime:
    ts = ensure_utc(value)
    return ts.replace(minute=0, second=0, microsecond=0)


def segment_key_from_point(lat: float, lng: float, precision: int = 2) -> str:
    return f"seg:{round(float(lat), precision)}:{round(float(lng), precision)}"


def tile_key_from_point(lat: float, lng: float, precision: int = 2) -> str:
    return f"tile:{round(float(lat), precision)}:{round(float(lng), precision)}"


def generate_demo_gps_traces(
    *,
    start_at: datetime | None = None,
    points: int = 240,
    source: str = "seed_demo",
    mode: str = "voiture",
) -> list[dict[str, Any]]:
    ts0 = ensure_utc(start_at or (datetime.now(timezone.utc) - timedelta(hours=6)))
    out: list[dict[str, Any]] = []
    for i in range(max(0, points)):
        angle = (i / 24.0) * math.pi
        lat = COTONOU_CENTER_LAT + (0.015 * math.sin(angle))
        lng = COTONOU_CENTER_LNG + (0.02 * math.cos(angle))
        out.append(
            {
                "trace_id": f"demo-{ts0.date().isoformat()}-{i}",
                "source": source,
                "device_hash": f"demo-device-{i % 6}",
                "mode": mode,
                "recorded_at": ts0 + timedelta(seconds=i * 90),
                "lat": lat,
                "lng": lng,
                "speed_kph": 24.0 + ((i % 7) * 2.2),
                "heading_deg": float((i * 17) % 360),
                "accuracy_m": 9.0 + float(i % 4),
                "payload": {"seed": True, "idx": i},
            }
        )
    return out


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = max(0.0, min(1.0, p)) * (len(sorted_values) - 1)
    lower = int(rank)
    upper = min(len(sorted_values) - 1, lower + 1)
    weight = rank - lower
    return (sorted_values[lower] * (1.0 - weight)) + (sorted_values[upper] * weight)


def _safe_speed(speed_kph: float | None) -> float | None:
    if speed_kph is None:
        return None
    speed = float(speed_kph)
    if speed <= 0:
        return None
    return min(speed, 180.0)


async def ingest_gps_traces(db: AsyncSession, traces: list[dict[str, Any]]) -> int:
    rows: list[dict[str, Any]] = []
    for row in traces:
        lat = float(row["lat"])
        lng = float(row["lng"])
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            continue

        recorded_at = row.get("recorded_at")
        if isinstance(recorded_at, str):
            recorded_at_dt = datetime.fromisoformat(recorded_at)
        elif isinstance(recorded_at, datetime):
            recorded_at_dt = recorded_at
        else:
            continue

        rows.append(
            {
                "trace_id": str(row.get("trace_id") or "").strip()[:128],
                "source": str(row.get("source") or "mobile_app")[:50],
                "device_hash": (str(row.get("device_hash"))[:128] if row.get("device_hash") else None),
                "mode": str(row.get("mode") or "voiture")[:20],
                "recorded_at": ensure_utc(recorded_at_dt),
                "lat": lat,
                "lng": lng,
                "speed_kph": _safe_speed(row.get("speed_kph")),
                "heading_deg": (float(row["heading_deg"]) if row.get("heading_deg") is not None else None),
                "accuracy_m": (float(row["accuracy_m"]) if row.get("accuracy_m") is not None else None),
                "payload": row.get("payload") if isinstance(row.get("payload"), dict) else None,
            }
        )

    if not rows:
        return 0

    stmt = (
        pg_insert(GpsTraceRaw)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_gps_traces_raw_trace_recorded")
        .returning(GpsTraceRaw.id)
    )
    inserted = (await db.execute(stmt)).scalars().all()
    await db.commit()
    return len(inserted)


async def ingest_gps_telemetry_v1(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    traces: list[dict[str, Any]],
    idempotency_prefix: str = "seed",
) -> int:
    rows: list[dict[str, Any]] = []
    for idx, row in enumerate(traces):
        lat = float(row["lat"])
        lng = float(row["lng"])
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            continue

        recorded_at = row.get("recorded_at")
        if isinstance(recorded_at, str):
            recorded_at_dt = datetime.fromisoformat(recorded_at)
        elif isinstance(recorded_at, datetime):
            recorded_at_dt = recorded_at
        else:
            continue

        pseudo_source = str(row.get("device_hash") or row.get("trace_id") or "seed-device")
        pseudo_device_id = f"seed_{pseudo_source.strip().lower()[:64]}"
        rows.append(
            {
                "user_id": user_id,
                "pseudo_device_id": pseudo_device_id,
                "idempotency_key": f"{idempotency_prefix}-{idx}",
                "recorded_at": ensure_utc(recorded_at_dt),
                "lat": lat,
                "lng": lng,
                "speed_kph": _safe_speed(row.get("speed_kph")),
                "heading": (float(row["heading_deg"]) if row.get("heading_deg") is not None else None),
                "accuracy_m": (float(row["accuracy_m"]) if row.get("accuracy_m") is not None else None),
                "mode": str(row.get("mode") or "voiture")[:20],
                "trip_hint": None,
                "payload": row.get("payload") if isinstance(row.get("payload"), dict) else None,
            }
        )

    if not rows:
        return 0

    stmt = (
        pg_insert(GpsTelemetryRawV1)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_gps_telemetry_raw_v1_pseudo_recorded_loc_mode")
        .returning(GpsTelemetryRawV1.id)
    )
    inserted = (await db.execute(stmt)).scalars().all()
    await db.commit()
    return len(inserted)


async def ingest_weather_buckets(db: AsyncSession, buckets: list[dict[str, Any]]) -> int:
    rows: list[dict[str, Any]] = []
    for row in buckets:
        start = row.get("bucket_start")
        end = row.get("bucket_end")
        if isinstance(start, str):
            start = datetime.fromisoformat(start)
        if isinstance(end, str):
            end = datetime.fromisoformat(end)
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            continue

        rows.append(
            {
                "bucket_start": hour_bucket(ensure_utc(start)),
                "bucket_end": hour_bucket(ensure_utc(end)),
                "tile_key": str(row.get("tile_key") or tile_key_from_point(COTONOU_CENTER_LAT, COTONOU_CENTER_LNG))[:64],
                "source": str(row.get("source") or "open_meteo")[:50],
                "precipitation_mm": (float(row["precipitation_mm"]) if row.get("precipitation_mm") is not None else None),
                "temperature_c": (float(row["temperature_c"]) if row.get("temperature_c") is not None else None),
                "wind_speed_kph": (float(row["wind_speed_kph"]) if row.get("wind_speed_kph") is not None else None),
                "quality_flag": str(row.get("quality_flag") or "ok")[:30],
                "payload": row.get("payload") if isinstance(row.get("payload"), dict) else None,
            }
        )

    if not rows:
        return 0

    stmt = pg_insert(WeatherBucket).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_weather_buckets_start_tile",
        set_={
            "bucket_end": stmt.excluded.bucket_end,
            "source": stmt.excluded.source,
            "precipitation_mm": stmt.excluded.precipitation_mm,
            "temperature_c": stmt.excluded.temperature_c,
            "wind_speed_kph": stmt.excluded.wind_speed_kph,
            "quality_flag": stmt.excluded.quality_flag,
            "payload": stmt.excluded.payload,
            "created_at": func.now(),
        },
    )
    await db.execute(stmt)
    await db.commit()
    return len(rows)


async def map_match_recent_raw_traces(db: AsyncSession, *, limit: int = 5000) -> int:
    stmt = (
        select(GpsTraceRaw)
        .outerjoin(GpsTraceMatched, GpsTraceMatched.raw_trace_id == GpsTraceRaw.id)
        .where(GpsTraceMatched.id.is_(None))
        .order_by(GpsTraceRaw.recorded_at.asc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    if not rows:
        return 0

    matched_rows = []
    for row in rows:
        snapped_lat = round(float(row.lat), 5)
        snapped_lng = round(float(row.lng), 5)
        accuracy = row.accuracy_m if row.accuracy_m is not None else 20.0
        confidence = max(0.25, min(0.99, 1.0 - (float(accuracy) / 120.0)))
        matched_rows.append(
            {
                "raw_trace_id": row.id,
                "segment_key": segment_key_from_point(snapped_lat, snapped_lng),
                "snapped_lat": snapped_lat,
                "snapped_lng": snapped_lng,
                "distance_to_segment_m": min(float(accuracy), 80.0),
                "confidence_score": round(confidence, 3),
                "matched_at": ensure_utc(row.recorded_at),
            }
        )

    stmt = (
        pg_insert(GpsTraceMatched)
        .values(matched_rows)
        .on_conflict_do_nothing(index_elements=["raw_trace_id"])
        .returning(GpsTraceMatched.id)
    )
    inserted = (await db.execute(stmt)).scalars().all()
    await db.commit()
    return len(inserted)


async def backfill_incident_events(db: AsyncSession, *, lookback_days: int = 45) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, lookback_days))
    stmt = (
        select(Contribution)
        .where(
            Contribution.status == ContributionStatus.published,
            Contribution.published_at.is_not(None),
            Contribution.published_at >= cutoff,
            Contribution.lat.is_not(None),
            Contribution.lng.is_not(None),
        )
        .order_by(Contribution.published_at.desc())
        .limit(10000)
    )
    contributions = (await db.execute(stmt)).scalars().all()
    if not contributions:
        return 0

    rows = []
    for item in contributions:
        rows.append(
            {
                "contribution_id": item.id,
                "source": "contribution",
                "category": item.category,
                "severity": "medium",
                "lat": item.lat,
                "lng": item.lng,
                "event_at": ensure_utc(item.published_at),
                "payload": {"title": item.title, "status": item.status.value},
            }
        )

    stmt = pg_insert(IncidentEvent).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_incident_events_contribution_id",
        set_={
            "category": stmt.excluded.category,
            "severity": stmt.excluded.severity,
            "lat": stmt.excluded.lat,
            "lng": stmt.excluded.lng,
            "event_at": stmt.excluded.event_at,
            "payload": stmt.excluded.payload,
        },
    )
    await db.execute(stmt)
    await db.commit()
    return len(rows)


async def build_segment_speed_observations(
    db: AsyncSession,
    *,
    lookback_hours: int = 168,
    bucket_minutes: int = 15,
    min_sample_count: int = 2,
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, lookback_hours))
    stmt = (
        select(
            GpsTraceMatched.segment_key,
            GpsTraceMatched.snapped_lat,
            GpsTraceMatched.snapped_lng,
            GpsTraceRaw.mode,
            GpsTraceRaw.speed_kph,
            GpsTraceRaw.recorded_at,
        )
        .join(GpsTraceRaw, GpsTraceRaw.id == GpsTraceMatched.raw_trace_id)
        .where(GpsTraceRaw.recorded_at >= cutoff)
    )
    rows = (await db.execute(stmt)).all()
    if not rows:
        return 0

    grouped: dict[tuple[str, datetime, str], dict[str, Any]] = {}
    for segment_key, snapped_lat, snapped_lng, mode, speed_kph, recorded_at in rows:
        normalized_speed = _safe_speed(speed_kph)
        if normalized_speed is None:
            continue

        key = (str(segment_key), bucket_start(ensure_utc(recorded_at), bucket_minutes), str(mode or "voiture"))
        item = grouped.setdefault(
            key,
            {
                "speeds": [],
                "segment_lat": float(snapped_lat),
                "segment_lng": float(snapped_lng),
            },
        )
        item["speeds"].append(float(normalized_speed))

    upsert_rows: list[dict[str, Any]] = []
    for (segment_key, start, mode), payload in grouped.items():
        speeds = payload["speeds"]
        if len(speeds) < max(1, min_sample_count):
            continue

        avg_speed = sum(speeds) / len(speeds)
        upsert_rows.append(
            {
                "segment_key": segment_key,
                "bucket_start": start,
                "mode": mode,
                "segment_lat": payload["segment_lat"],
                "segment_lng": payload["segment_lng"],
                "sample_count": len(speeds),
                "avg_speed_kph": round(avg_speed, 3),
                "p50_speed_kph": round(float(median(speeds)), 3),
                "p95_speed_kph": round(_percentile(speeds, 0.95), 3),
                "source_count": 1,
            }
        )

    if not upsert_rows:
        return 0

    stmt = pg_insert(SegmentSpeedObservation).values(upsert_rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_segment_speed_observations_key_bucket_mode",
        set_={
            "segment_lat": stmt.excluded.segment_lat,
            "segment_lng": stmt.excluded.segment_lng,
            "sample_count": stmt.excluded.sample_count,
            "avg_speed_kph": stmt.excluded.avg_speed_kph,
            "p50_speed_kph": stmt.excluded.p50_speed_kph,
            "p95_speed_kph": stmt.excluded.p95_speed_kph,
            "source_count": stmt.excluded.source_count,
            "created_at": func.now(),
        },
    )
    await db.execute(stmt)
    await db.commit()
    return len(upsert_rows)


async def build_training_dataset_v1(
    db: AsyncSession,
    *,
    lookback_hours: int = 168,
    feature_version: str = "v1",
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, lookback_hours))

    observations = (
        await db.execute(
            select(SegmentSpeedObservation)
            .where(SegmentSpeedObservation.bucket_start >= cutoff)
            .order_by(SegmentSpeedObservation.bucket_start.asc())
        )
    ).scalars().all()
    if not observations:
        return 0

    weather_rows = (
        await db.execute(
            select(
                WeatherBucket.bucket_start,
                WeatherBucket.tile_key,
                WeatherBucket.precipitation_mm,
            ).where(WeatherBucket.bucket_start >= cutoff - timedelta(hours=1))
        )
    ).all()
    weather_map = {
        (hour_bucket(start), str(tile_key)): float(precip) if precip is not None else None
        for start, tile_key, precip in weather_rows
    }

    incident_rows = (
        await db.execute(
            select(IncidentEvent.event_at, IncidentEvent.lat, IncidentEvent.lng).where(
                IncidentEvent.event_at >= cutoff,
                IncidentEvent.lat.is_not(None),
                IncidentEvent.lng.is_not(None),
            )
        )
    ).all()
    incident_map: dict[tuple[datetime, str], int] = defaultdict(int)
    for event_at, lat, lng in incident_rows:
        key = (hour_bucket(ensure_utc(event_at)), tile_key_from_point(float(lat), float(lng)))
        incident_map[key] += 1

    history: dict[str, list[float]] = defaultdict(list)
    upsert_rows: list[dict[str, Any]] = []
    for obs in observations:
        speed = float(obs.avg_speed_kph)
        if speed <= 0:
            continue

        ts = ensure_utc(obs.bucket_start)
        tile_key = tile_key_from_point(float(obs.segment_lat), float(obs.segment_lng))
        weather_key = (hour_bucket(ts), tile_key)

        previous = history[obs.segment_key]
        historical_avg = (sum(previous) / len(previous)) if previous else speed
        history[obs.segment_key].append(speed)

        distance_m = 1000.0
        travel_time_sec = distance_m / (speed * (1000.0 / 3600.0))

        upsert_rows.append(
            {
                "segment_key": obs.segment_key,
                "bucket_start": ts,
                "mode": obs.mode,
                "travel_time_sec": round(travel_time_sec, 3),
                "distance_m": distance_m,
                "avg_speed_kph": round(speed, 3),
                "historical_avg_speed_kph": round(float(historical_avg), 3),
                "incident_count": int(incident_map.get(weather_key, 0)),
                "precipitation_mm": weather_map.get(weather_key),
                "hour_of_day": ts.hour,
                "day_of_week": ts.weekday(),
                "is_weekend": ts.weekday() >= 5,
                "feature_version": feature_version,
                "label_source": "segment_speed_observations",
            }
        )

    if not upsert_rows:
        return 0

    stmt = pg_insert(TrafficTrainingDatasetV1).values(upsert_rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_traffic_training_dataset_v1_key_bucket_mode_feature",
        set_={
            "travel_time_sec": stmt.excluded.travel_time_sec,
            "distance_m": stmt.excluded.distance_m,
            "avg_speed_kph": stmt.excluded.avg_speed_kph,
            "historical_avg_speed_kph": stmt.excluded.historical_avg_speed_kph,
            "incident_count": stmt.excluded.incident_count,
            "precipitation_mm": stmt.excluded.precipitation_mm,
            "hour_of_day": stmt.excluded.hour_of_day,
            "day_of_week": stmt.excluded.day_of_week,
            "is_weekend": stmt.excluded.is_weekend,
            "label_source": stmt.excluded.label_source,
            "created_at": func.now(),
        },
    )
    await db.execute(stmt)
    await db.commit()
    return len(upsert_rows)


def _parse_tile_key(tile_key: str) -> tuple[float | None, float | None]:
    parts = str(tile_key).split(":")
    if len(parts) != 3:
        return None, None
    try:
        return float(parts[1]), float(parts[2])
    except ValueError:
        return None, None


def _derive_geo_context(tile_key: str) -> dict[str, str | None]:
    lat, lng = _parse_tile_key(tile_key)
    if lat is None or lng is None:
        return {
            "quartier": "unknown",
            "arrondissement": "unknown",
            "commune": "cotonou",
            "road_class": "secondary",
        }

    if lat < 6.35:
        quartier = "fifadji"
    elif lat < 6.38:
        quartier = "ganhi"
    else:
        quartier = "akpakpa"

    if lng < 2.41:
        arrondissement = "arr_1"
    elif lng < 2.45:
        arrondissement = "arr_2"
    else:
        arrondissement = "arr_3"

    road_class = "primary" if int(abs((lat + lng) * 1000)) % 3 == 0 else "secondary"
    return {
        "quartier": quartier,
        "arrondissement": arrondissement,
        "commune": "cotonou",
        "road_class": road_class,
    }


def _density_bucket(point_count: int) -> str:
    if point_count <= 5:
        return "low"
    if point_count <= 15:
        return "medium"
    return "high"


async def build_training_dataset_v2(
    db: AsyncSession,
    *,
    lookback_hours: int = 168,
    feature_version: str = "v2",
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, lookback_hours))

    rows = (
        await db.execute(
            select(
                TripPointV1.trip_id,
                TripPointV1.recorded_at,
                TripPointV1.speed_kph,
                TripPointV1.accuracy_m,
                TripPointV1.match_confidence,
                TripPointV1.segment_key,
                TripPointV1.tile_key,
                TripSessionV1.mode,
            )
            .join(TripSessionV1, TripSessionV1.trip_id == TripPointV1.trip_id)
            .where(TripPointV1.recorded_at >= cutoff)
            .order_by(TripPointV1.recorded_at.asc())
            .limit(250_000)
        )
    ).all()
    if not rows:
        return 0

    weather_rows = (
        await db.execute(
            select(
                WeatherBucket.bucket_start,
                WeatherBucket.tile_key,
                WeatherBucket.precipitation_mm,
            ).where(WeatherBucket.bucket_start >= cutoff - timedelta(hours=1))
        )
    ).all()
    weather_map = {
        (hour_bucket(start), str(tile_key)): (float(precip) if precip is not None else None)
        for start, tile_key, precip in weather_rows
    }

    incident_rows = (
        await db.execute(
            select(IncidentEvent.event_at, IncidentEvent.lat, IncidentEvent.lng).where(
                IncidentEvent.event_at >= cutoff,
                IncidentEvent.lat.is_not(None),
                IncidentEvent.lng.is_not(None),
            )
        )
    ).all()
    incident_map: dict[tuple[datetime, str], int] = defaultdict(int)
    for event_at, lat, lng in incident_rows:
        key = (hour_bucket(ensure_utc(event_at)), tile_key_from_point(float(lat), float(lng)))
        incident_map[key] += 1

    grouped: dict[tuple[str, datetime, str, str], dict[str, Any]] = {}
    observed_tile_keys: set[str] = set()
    for trip_id, recorded_at, speed_kph, accuracy_m, match_confidence, segment_key, tile_key, mode in rows:
        if not segment_key:
            continue
        tile = str(tile_key or "")
        if not tile:
            continue

        ts = ensure_utc(recorded_at)
        bucket = bucket_start(ts, 15)
        key = (str(segment_key), bucket, str(mode or "voiture"), tile)
        payload = grouped.setdefault(
            key,
            {
                "speeds": [],
                "accuracies": [],
                "confidences": [],
                "point_count": 0,
                "stops_count": 0,
                "trip_ids": set(),
            },
        )

        payload["point_count"] += 1
        payload["trip_ids"].add(trip_id)

        speed = _safe_speed(speed_kph)
        if speed is not None:
            payload["speeds"].append(float(speed))
            if float(speed) <= 3.0:
                payload["stops_count"] += 1

        if accuracy_m is not None:
            payload["accuracies"].append(float(accuracy_m))
        if match_confidence is not None:
            payload["confidences"].append(float(match_confidence))

        observed_tile_keys.add(tile)

    if not grouped:
        return 0

    existing_geo = (
        await db.execute(
            select(GeoContextCacheV1).where(GeoContextCacheV1.tile_key.in_(list(observed_tile_keys)))
        )
    ).scalars().all()
    geo_map: dict[str, dict[str, str | None]] = {
        row.tile_key: {
            "quartier": row.quartier,
            "arrondissement": row.arrondissement,
            "commune": row.commune,
            "road_class": row.road_class,
        }
        for row in existing_geo
    }

    missing_tiles = [tile for tile in observed_tile_keys if tile not in geo_map]
    if missing_tiles:
        derived_rows = []
        for tile in missing_tiles:
            derived = _derive_geo_context(tile)
            geo_map[tile] = derived
            derived_rows.append(
                {
                    "tile_key": tile,
                    "quartier": derived.get("quartier"),
                    "arrondissement": derived.get("arrondissement"),
                    "commune": derived.get("commune"),
                    "road_class": derived.get("road_class"),
                }
            )

        stmt_geo = pg_insert(GeoContextCacheV1).values(derived_rows)
        stmt_geo = stmt_geo.on_conflict_do_update(
            index_elements=["tile_key"],
            set_={
                "quartier": stmt_geo.excluded.quartier,
                "arrondissement": stmt_geo.excluded.arrondissement,
                "commune": stmt_geo.excluded.commune,
                "road_class": stmt_geo.excluded.road_class,
                "updated_at": func.now(),
            },
        )
        await db.execute(stmt_geo)

    upsert_rows: list[dict[str, Any]] = []
    for (segment_key, bucket, mode, tile), payload in grouped.items():
        speeds: list[float] = payload["speeds"]
        if not speeds:
            continue

        avg_speed = sum(speeds) / len(speeds)
        p50 = float(median(speeds))
        p95 = _percentile(speeds, 0.95)
        stops_count = int(payload["stops_count"])
        point_count = int(payload["point_count"])
        stop_ratio = (stops_count / point_count) if point_count else 0.0
        distance_m = 1000.0
        travel_time_sec = distance_m / max(avg_speed * (1000.0 / 3600.0), 0.1)

        ts = ensure_utc(bucket)
        weather_key = (hour_bucket(ts), tile)
        is_peak = (7 <= ts.hour < 10) or (17 <= ts.hour < 20)
        geo = geo_map.get(tile) or _derive_geo_context(tile)

        accuracies = payload["accuracies"]
        confidences = payload["confidences"]

        upsert_rows.append(
            {
                "segment_key": segment_key,
                "tile_key": tile,
                "bucket_start": ts,
                "mode": mode,
                "travel_time_sec": round(travel_time_sec, 3),
                "distance_m": distance_m,
                "avg_speed_kph": round(avg_speed, 3),
                "p50_speed_kph": round(p50, 3),
                "p95_speed_kph": round(p95, 3),
                "stops_count": stops_count,
                "stop_ratio": round(stop_ratio, 6),
                "incident_count_nearby": int(incident_map.get(weather_key, 0)),
                "precipitation_mm": weather_map.get(weather_key),
                "gps_accuracy_m": (round(sum(accuracies) / len(accuracies), 3) if accuracies else None),
                "match_confidence": (round(sum(confidences) / len(confidences), 3) if confidences else None),
                "hour_of_day": ts.hour,
                "day_of_week": ts.weekday(),
                "is_weekend": ts.weekday() >= 5,
                "is_peak": is_peak,
                "road_class": geo.get("road_class"),
                "quartier": geo.get("quartier"),
                "arrondissement": geo.get("arrondissement"),
                "density_bucket": _density_bucket(point_count),
                "feature_version": feature_version,
                "label_source": "trip_points_v1",
            }
        )

    if not upsert_rows:
        return 0

    stmt = pg_insert(TrafficTrainingDatasetV2).values(upsert_rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_traffic_training_dataset_v2_key_bucket_mode_feature_label",
        set_={
            "tile_key": stmt.excluded.tile_key,
            "travel_time_sec": stmt.excluded.travel_time_sec,
            "distance_m": stmt.excluded.distance_m,
            "avg_speed_kph": stmt.excluded.avg_speed_kph,
            "p50_speed_kph": stmt.excluded.p50_speed_kph,
            "p95_speed_kph": stmt.excluded.p95_speed_kph,
            "stops_count": stmt.excluded.stops_count,
            "stop_ratio": stmt.excluded.stop_ratio,
            "incident_count_nearby": stmt.excluded.incident_count_nearby,
            "precipitation_mm": stmt.excluded.precipitation_mm,
            "gps_accuracy_m": stmt.excluded.gps_accuracy_m,
            "match_confidence": stmt.excluded.match_confidence,
            "hour_of_day": stmt.excluded.hour_of_day,
            "day_of_week": stmt.excluded.day_of_week,
            "is_weekend": stmt.excluded.is_weekend,
            "is_peak": stmt.excluded.is_peak,
            "road_class": stmt.excluded.road_class,
            "quartier": stmt.excluded.quartier,
            "arrondissement": stmt.excluded.arrondissement,
            "density_bucket": stmt.excluded.density_bucket,
            "created_at": func.now(),
        },
    )
    await db.execute(stmt)
    await db.commit()
    return len(upsert_rows)


async def compute_data_quality_report(db: AsyncSession) -> dict[str, Any]:
    async def _count(model: Any) -> int:
        return int((await db.execute(select(func.count()).select_from(model))).scalar_one() or 0)

    gps_raw_total = await _count(GpsTraceRaw)
    gps_matched_total = await _count(GpsTraceMatched)
    telemetry_raw_total = await _count(GpsTelemetryRawV1)
    telemetry_matched_total = await _count(GpsTelemetryMatchedV1)
    trip_sessions_total = await _count(TripSessionV1)
    trip_points_total = await _count(TripPointV1)
    segment_total = await _count(SegmentSpeedObservation)
    incident_total = await _count(IncidentEvent)
    weather_total = await _count(WeatherBucket)
    training_v1_total = await _count(TrafficTrainingDatasetV1)
    training_v2_total = await _count(TrafficTrainingDatasetV2)

    gps_valid_coords = int(
        (
            await db.execute(
                select(func.count())
                .select_from(GpsTraceRaw)
                .where(
                    and_(
                        GpsTraceRaw.lat.between(-90.0, 90.0),
                        GpsTraceRaw.lng.between(-180.0, 180.0),
                    )
                )
            )
        ).scalar_one()
        or 0
    )
    gps_missing_speed = int(
        (
            await db.execute(
                select(func.count()).select_from(GpsTraceRaw).where(GpsTraceRaw.speed_kph.is_(None))
            )
        ).scalar_one()
        or 0
    )

    gps_time_min, gps_time_max = (
        await db.execute(select(func.min(GpsTraceRaw.recorded_at), func.max(GpsTraceRaw.recorded_at)))
    ).one()
    telemetry_time_min, telemetry_time_max = (
        await db.execute(select(func.min(GpsTelemetryRawV1.recorded_at), func.max(GpsTelemetryRawV1.recorded_at)))
    ).one()
    weather_time_min, weather_time_max = (
        await db.execute(select(func.min(WeatherBucket.bucket_start), func.max(WeatherBucket.bucket_start)))
    ).one()

    v2_distinct_hours = int(
        (
            await db.execute(
                select(func.count(func.distinct(TrafficTrainingDatasetV2.hour_of_day))).where(
                    TrafficTrainingDatasetV2.feature_version == "v2"
                )
            )
        ).scalar_one()
        or 0
    )
    v2_distinct_days = int(
        (
            await db.execute(
                select(func.count(func.distinct(TrafficTrainingDatasetV2.day_of_week))).where(
                    TrafficTrainingDatasetV2.feature_version == "v2"
                )
            )
        ).scalar_one()
        or 0
    )

    v2_valid_points = int(
        (
            await db.execute(
                select(func.count())
                .select_from(TripPointV1)
                .where(
                    TripPointV1.snapped_lat.between(-90.0, 90.0),
                    TripPointV1.snapped_lng.between(-180.0, 180.0),
                )
            )
        ).scalar_one()
        or 0
    )

    match_rate = (gps_matched_total / gps_raw_total) if gps_raw_total else 0.0
    telemetry_match_rate = (
        telemetry_matched_total / telemetry_raw_total if telemetry_raw_total else 0.0
    )
    warnings: list[str] = []
    if gps_raw_total == 0:
        warnings.append("gps_traces_raw_empty")
    if gps_raw_total > 0 and match_rate < 0.6:
        warnings.append("gps_match_rate_low")
    if weather_total == 0:
        warnings.append("weather_buckets_empty")
    if training_v1_total == 0:
        warnings.append("training_dataset_v1_empty")
    if training_v2_total == 0:
        warnings.append("training_dataset_v2_empty")
    if training_v2_total > 0 and v2_distinct_hours < 8:
        warnings.append("training_dataset_v2_hour_coverage_low")
    if training_v2_total > 0 and v2_distinct_days < 3:
        warnings.append("training_dataset_v2_day_coverage_low")

    return {
        "status": "ok" if not warnings else "degraded",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tables": {
            "gps_traces_raw": gps_raw_total,
            "gps_traces_matched": gps_matched_total,
            "gps_telemetry_raw_v1": telemetry_raw_total,
            "gps_telemetry_matched_v1": telemetry_matched_total,
            "trip_sessions_v1": trip_sessions_total,
            "trip_points_v1": trip_points_total,
            "segment_speed_observations": segment_total,
            "incident_events": incident_total,
            "weather_buckets": weather_total,
            "traffic_training_dataset_v1": training_v1_total,
            "traffic_training_dataset_v2": training_v2_total,
        },
        "quality": {
            "gps_valid_coordinate_ratio": (gps_valid_coords / gps_raw_total) if gps_raw_total else 0.0,
            "gps_missing_speed_ratio": (gps_missing_speed / gps_raw_total) if gps_raw_total else 0.0,
            "gps_match_rate": match_rate,
            "v2": {
                "valid_points_ratio": (
                    (v2_valid_points / trip_points_total)
                    if trip_points_total
                    else 0.0
                ),
                "match_rate": telemetry_match_rate,
                "hour_coverage_ratio": v2_distinct_hours / 24.0,
                "day_coverage_ratio": v2_distinct_days / 7.0,
                "rows": training_v2_total,
            },
        },
        "time_ranges": {
            "gps_traces_raw": {
                "min": ensure_utc(gps_time_min).isoformat() if gps_time_min else None,
                "max": ensure_utc(gps_time_max).isoformat() if gps_time_max else None,
            },
            "gps_telemetry_raw_v1": {
                "min": ensure_utc(telemetry_time_min).isoformat() if telemetry_time_min else None,
                "max": ensure_utc(telemetry_time_max).isoformat() if telemetry_time_max else None,
            },
            "weather_buckets": {
                "min": ensure_utc(weather_time_min).isoformat() if weather_time_min else None,
                "max": ensure_utc(weather_time_max).isoformat() if weather_time_max else None,
            },
        },
        "warnings": warnings,
    }


def evaluate_data_quality_gates(
    report: dict[str, Any],
    thresholds: dict[str, float | int] | None = None,
) -> dict[str, Any]:
    thresholds_used: dict[str, float | int] = dict(DEFAULT_DATA_QUALITY_THRESHOLDS)
    if thresholds:
        for key, value in thresholds.items():
            if key in thresholds_used:
                thresholds_used[key] = value

    tables = report.get("tables") if isinstance(report.get("tables"), dict) else {}
    quality = report.get("quality") if isinstance(report.get("quality"), dict) else {}
    quality_v2 = quality.get("v2") if isinstance(quality.get("v2"), dict) else {}

    checks = [
        ("min_gps_traces_raw", float(tables.get("gps_traces_raw", 0.0)), ">="),
        ("min_weather_buckets", float(tables.get("weather_buckets", 0.0)), ">="),
        (
            "min_training_dataset_v2_rows",
            float(quality_v2.get("rows", tables.get("traffic_training_dataset_v2", 0.0))),
            ">=",
        ),
        ("min_gps_match_rate", float(quality.get("gps_match_rate", 0.0)), ">="),
        ("min_telemetry_match_rate", float(quality_v2.get("match_rate", 0.0)), ">="),
        ("min_v2_valid_points_ratio", float(quality_v2.get("valid_points_ratio", 0.0)), ">="),
        ("min_v2_hour_coverage_ratio", float(quality_v2.get("hour_coverage_ratio", 0.0)), ">="),
        ("min_v2_day_coverage_ratio", float(quality_v2.get("day_coverage_ratio", 0.0)), ">="),
        ("max_gps_missing_speed_ratio", float(quality.get("gps_missing_speed_ratio", 1.0)), "<="),
    ]

    failures: list[dict[str, Any]] = []
    for gate, actual, op in checks:
        expected = float(thresholds_used[gate])
        passed = actual >= expected if op == ">=" else actual <= expected
        if not passed:
            failures.append(
                {
                    "gate": gate,
                    "actual": actual,
                    "expected": expected,
                    "op": op,
                }
            )

    return {
        "pass": not failures,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "thresholds_used": thresholds_used,
        "failures": failures,
    }
