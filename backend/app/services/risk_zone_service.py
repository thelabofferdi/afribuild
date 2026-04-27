from __future__ import annotations

import hashlib
import json
from contextlib import suppress
from datetime import datetime, timedelta, timezone

from redis.asyncio import from_url
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.traffic import IncidentEvent, SegmentSpeedObservation, WeatherBucket
from app.services.traffic_data_service import tile_key_from_point


SEVERITY_WEIGHTS = {
    "low": 0.75,
    "medium": 1.0,
    "high": 1.3,
    "critical": 1.5,
}


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _risk_level(value: float) -> str:
    if value >= 0.67:
        return "high"
    if value >= 0.34:
        return "medium"
    return "low"


def _parse_tile_center(tile_key: str) -> tuple[float | None, float | None]:
    parts = str(tile_key).split(":")
    if len(parts) != 3:
        return None, None
    try:
        lat = float(parts[1])
        lng = float(parts[2])
    except ValueError:
        return None, None
    return lat, lng


def _cache_key(*, min_lat: float, max_lat: float, min_lng: float, max_lng: float, since_hours: int, mode: str, limit: int) -> str:
    payload = {
        "min_lat": round(float(min_lat), 5),
        "max_lat": round(float(max_lat), 5),
        "min_lng": round(float(min_lng), 5),
        "max_lng": round(float(max_lng), 5),
        "since_hours": int(since_hours),
        "mode": str(mode),
        "limit": int(limit),
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"risk:zones:{digest}"


async def _get_cached(cache_key: str) -> dict | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key)
    except RedisError:
        return None
    finally:
        with suppress(Exception):
            await client.aclose()

    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None

    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    payload["meta"] = {
        **meta,
        "cached": True,
    }
    return payload


async def _set_cached(cache_key: str, payload: dict) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(
            cache_key,
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
            ex=int(max(30, settings.RISK_ZONE_CACHE_TTL_SECONDS)),
        )
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()


async def compute_risk_zones(
    db: AsyncSession,
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    since_hours: int,
    mode: str,
    limit: int,
) -> dict:
    cache_key = _cache_key(
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        since_hours=since_hours,
        mode=mode,
        limit=limit,
    )
    cached = await _get_cached(cache_key)
    if cached is not None:
        return cached

    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(since_hours)))

    incident_rows = (
        await db.execute(
            select(IncidentEvent.lat, IncidentEvent.lng, IncidentEvent.severity)
            .where(
                IncidentEvent.event_at >= cutoff,
                IncidentEvent.lat.is_not(None),
                IncidentEvent.lng.is_not(None),
                IncidentEvent.lat.between(min_lat, max_lat),
                IncidentEvent.lng.between(min_lng, max_lng),
            )
            .limit(5000)
        )
    ).all()

    speed_rows = (
        await db.execute(
            select(
                SegmentSpeedObservation.segment_lat,
                SegmentSpeedObservation.segment_lng,
                SegmentSpeedObservation.avg_speed_kph,
            )
            .where(
                SegmentSpeedObservation.bucket_start >= cutoff,
                SegmentSpeedObservation.mode == mode,
                SegmentSpeedObservation.segment_lat.between(min_lat, max_lat),
                SegmentSpeedObservation.segment_lng.between(min_lng, max_lng),
            )
            .limit(10000)
        )
    ).all()

    zones: dict[str, dict] = {}

    for lat, lng, severity in incident_rows:
        tile_key = tile_key_from_point(float(lat), float(lng), precision=2)
        zone = zones.setdefault(tile_key, {"incident_count": 0, "incident_weight": 0.0, "speeds": []})
        zone["incident_count"] += 1
        sev = str(severity or "medium").strip().lower()
        zone["incident_weight"] += SEVERITY_WEIGHTS.get(sev, 1.0)

    for lat, lng, avg_speed_kph in speed_rows:
        if avg_speed_kph is None or float(avg_speed_kph) <= 0:
            continue
        tile_key = tile_key_from_point(float(lat), float(lng), precision=2)
        zone = zones.setdefault(tile_key, {"incident_count": 0, "incident_weight": 0.0, "speeds": []})
        zone["speeds"].append(float(avg_speed_kph))

    zone_keys = list(zones.keys())
    latest_weather_by_tile: dict[str, float] = {}
    if zone_keys:
        weather_rows = (
            await db.execute(
                select(
                    WeatherBucket.tile_key,
                    WeatherBucket.bucket_start,
                    WeatherBucket.precipitation_mm,
                )
                .where(
                    WeatherBucket.bucket_start >= cutoff - timedelta(hours=1),
                    WeatherBucket.tile_key.in_(zone_keys),
                )
                .order_by(WeatherBucket.bucket_start.desc())
            )
        ).all()

        latest_ts_by_tile: dict[str, datetime] = {}
        for tile_key, bucket_start, precipitation_mm in weather_rows:
            key = str(tile_key)
            if precipitation_mm is None:
                continue
            ts = bucket_start.astimezone(timezone.utc) if bucket_start.tzinfo else bucket_start.replace(tzinfo=timezone.utc)
            previous_ts = latest_ts_by_tile.get(key)
            if previous_ts is not None and ts <= previous_ts:
                continue
            latest_ts_by_tile[key] = ts
            latest_weather_by_tile[key] = float(precipitation_mm)

    all_speeds: list[float] = []
    for zone in zones.values():
        all_speeds.extend(zone["speeds"])
    global_avg_speed = (sum(all_speeds) / len(all_speeds)) if all_speeds else None

    items: list[dict] = []
    for tile_key, zone in zones.items():
        center_lat, center_lng = _parse_tile_center(tile_key)
        if center_lat is None or center_lng is None:
            continue

        incident_count = int(zone["incident_count"])
        incident_weight = float(zone["incident_weight"])
        zone_avg_speed = (sum(zone["speeds"]) / len(zone["speeds"])) if zone["speeds"] else None
        precipitation_mm = latest_weather_by_tile.get(tile_key)

        incident_density_score = _clip(incident_weight / 4.0, 0.0, 1.0)
        rain_score = _clip((precipitation_mm or 0.0) / 10.0, 0.0, 1.0)

        congestion_score = 0.0
        speed_drop_ratio = None
        if zone_avg_speed is not None and global_avg_speed and global_avg_speed > 0:
            speed_drop_ratio = _clip(1.0 - (zone_avg_speed / global_avg_speed), 0.0, 1.0)
            congestion_score = speed_drop_ratio

        risk_score = _clip(
            (0.5 * incident_density_score) + (0.2 * rain_score) + (0.3 * congestion_score),
            0.0,
            1.0,
        )
        if incident_count >= 3:
            risk_score = _clip(risk_score + 0.08, 0.0, 1.0)

        items.append(
            {
                "zone_id": tile_key,
                "center_lat": round(center_lat, 4),
                "center_lng": round(center_lng, 4),
                "risk_level": _risk_level(risk_score),
                "risk_score": round(risk_score, 3),
                "factors": {
                    "incident_count": incident_count,
                    "incident_density_score": round(incident_density_score, 3),
                    "precipitation_mm": round(float(precipitation_mm), 3) if precipitation_mm is not None else None,
                    "rain_score": round(rain_score, 3),
                    "avg_speed_kph": round(float(zone_avg_speed), 3) if zone_avg_speed is not None else None,
                    "speed_drop_ratio": round(float(speed_drop_ratio), 3) if speed_drop_ratio is not None else None,
                    "congestion_score": round(congestion_score, 3),
                },
            }
        )

    items.sort(key=lambda row: (-float(row["risk_score"]), -int(row["factors"]["incident_count"]), str(row["zone_id"])))
    output = {
        "items": items[: max(1, min(int(limit), 500))],
        "meta": {
            "total_count": len(items),
            "cached": False,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "inputs": {
                "min_lat": min_lat,
                "max_lat": max_lat,
                "min_lng": min_lng,
                "max_lng": max_lng,
                "since_hours": since_hours,
                "mode": mode,
                "limit": limit,
            },
        },
    }
    await _set_cached(cache_key, output)
    return output
