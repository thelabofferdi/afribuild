from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
import math
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.privacy import (
    GpsTelemetryMatchedV1,
    GpsTelemetryRawV1,
    PublicMobilityTileV2,
    TripPointV1,
    TripSessionV1,
    UserGpsConsent,
)
from app.services.traffic_data_service import bucket_start, segment_key_from_point, tile_key_from_point


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = (
        (math.sin(delta_phi / 2) ** 2)
        + (math.cos(phi1) * math.cos(phi2) * (math.sin(delta_lambda / 2) ** 2))
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return earth_radius * c


def _encode_cursor(start_at: datetime, trip_id: uuid.UUID) -> str:
    return f"{ensure_utc(start_at).isoformat()}|{trip_id}"


def _decode_cursor(value: str) -> tuple[datetime, uuid.UUID]:
    if "|" not in value:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cursor")
    ts_raw, id_raw = value.rsplit("|", 1)
    try:
        return ensure_utc(datetime.fromisoformat(ts_raw)), uuid.UUID(id_raw)
    except (ValueError, TypeError) as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cursor") from exc


async def map_match_telemetry_v1(db: AsyncSession, *, limit: int = 5000) -> int:
    stmt = (
        select(GpsTelemetryRawV1)
        .outerjoin(GpsTelemetryMatchedV1, GpsTelemetryMatchedV1.raw_id == GpsTelemetryRawV1.id)
        .where(GpsTelemetryMatchedV1.id.is_(None))
        .order_by(GpsTelemetryRawV1.recorded_at.asc())
        .limit(max(1, min(int(limit), 20_000)))
    )
    rows = (await db.execute(stmt)).scalars().all()
    if not rows:
        return 0

    upsert_rows: list[dict[str, Any]] = []
    for row in rows:
        snapped_lat = round(float(row.lat), 5)
        snapped_lng = round(float(row.lng), 5)
        accuracy_m = float(row.accuracy_m) if row.accuracy_m is not None else 20.0
        confidence = max(0.25, min(0.99, 1.0 - (accuracy_m / 120.0)))

        upsert_rows.append(
            {
                "raw_id": row.id,
                "segment_key": segment_key_from_point(snapped_lat, snapped_lng),
                "tile_key": tile_key_from_point(snapped_lat, snapped_lng),
                "snapped_lat": snapped_lat,
                "snapped_lng": snapped_lng,
                "match_confidence": round(confidence, 3),
                "matched_at": ensure_utc(row.recorded_at),
            }
        )

    stmt = (
        pg_insert(GpsTelemetryMatchedV1)
        .values(upsert_rows)
        .on_conflict_do_nothing(index_elements=["raw_id"])
        .returning(GpsTelemetryMatchedV1.id)
    )
    inserted = (await db.execute(stmt)).scalars().all()
    await db.commit()
    return len(inserted)


def _split_trip_stream(
    points: list[dict[str, Any]],
    *,
    gap_minutes: int,
    min_points: int,
) -> list[list[dict[str, Any]]]:
    if not points:
        return []

    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    max_gap = timedelta(minutes=max(1, int(gap_minutes)))

    for point in points:
        if not current:
            current.append(point)
            continue

        previous = current[-1]
        previous_ts = ensure_utc(previous["recorded_at"])
        current_ts = ensure_utc(point["recorded_at"])
        dt = current_ts - previous_ts
        jump_m = _haversine_m(
            float(previous["lat"]),
            float(previous["lng"]),
            float(point["lat"]),
            float(point["lng"]),
        )

        should_split = (
            dt > max_gap
            or str(previous.get("mode") or "voiture") != str(point.get("mode") or "voiture")
            or jump_m > 2500.0
        )
        if should_split:
            if len(current) >= max(2, min_points):
                groups.append(current)
            current = [point]
            continue
        current.append(point)

    if len(current) >= max(2, min_points):
        groups.append(current)
    return groups


def _trip_summary(points: list[dict[str, Any]]) -> dict[str, Any]:
    first = points[0]
    last = points[-1]
    start_at = ensure_utc(first["recorded_at"])
    end_at = ensure_utc(last["recorded_at"])

    distance_m = 0.0
    stops_count = 0
    for idx, item in enumerate(points):
        speed = item.get("speed_kph")
        if speed is not None and float(speed) <= 3.0:
            stops_count += 1
        if idx == 0:
            continue
        prev = points[idx - 1]
        prev_lat = float(prev.get("snapped_lat") if prev.get("snapped_lat") is not None else prev["lat"])
        prev_lng = float(prev.get("snapped_lng") if prev.get("snapped_lng") is not None else prev["lng"])
        cur_lat = float(item.get("snapped_lat") if item.get("snapped_lat") is not None else item["lat"])
        cur_lng = float(item.get("snapped_lng") if item.get("snapped_lng") is not None else item["lng"])
        distance_m += _haversine_m(prev_lat, prev_lng, cur_lat, cur_lng)

    return {
        "start_at": start_at,
        "end_at": end_at,
        "duration_s": max(0, int((end_at - start_at).total_seconds())),
        "distance_m": round(max(0.0, distance_m), 3),
        "stops_count": int(stops_count),
        "point_count": int(len(points)),
        "origin_lat": float(first["lat"]),
        "origin_lng": float(first["lng"]),
        "destination_lat": float(last["lat"]),
        "destination_lng": float(last["lng"]),
    }


def _stable_trip_id(
    *,
    user_id: uuid.UUID,
    pseudo_device_id: str,
    points: list[dict[str, Any]],
) -> uuid.UUID:
    first = points[0]
    last = points[-1]
    first_ts = ensure_utc(first["recorded_at"]).isoformat()
    last_ts = ensure_utc(last["recorded_at"]).isoformat()
    first_raw = str(first.get("raw_id") or "")
    last_raw = str(last.get("raw_id") or "")
    mode = str(first.get("mode") or "voiture")
    stable_key = "|".join(
        [
            str(user_id),
            str(pseudo_device_id),
            mode,
            first_ts,
            last_ts,
            first_raw,
            last_raw,
            str(len(points)),
        ]
    )
    return uuid.uuid5(uuid.NAMESPACE_URL, stable_key)


async def build_trip_sessions_v1(
    db: AsyncSession,
    *,
    lookback_hours: int = 72,
    gap_minutes: int = 20,
    min_points: int = 5,
    user_id: uuid.UUID | None = None,
) -> dict[str, int]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(lookback_hours)))
    stmt = (
        select(
            GpsTelemetryRawV1.id,
            GpsTelemetryRawV1.user_id,
            GpsTelemetryRawV1.pseudo_device_id,
            GpsTelemetryRawV1.mode,
            GpsTelemetryRawV1.recorded_at,
            GpsTelemetryRawV1.lat,
            GpsTelemetryRawV1.lng,
            GpsTelemetryRawV1.speed_kph,
            GpsTelemetryRawV1.accuracy_m,
            GpsTelemetryMatchedV1.snapped_lat,
            GpsTelemetryMatchedV1.snapped_lng,
            GpsTelemetryMatchedV1.match_confidence,
            GpsTelemetryMatchedV1.segment_key,
            GpsTelemetryMatchedV1.tile_key,
        )
        .outerjoin(GpsTelemetryMatchedV1, GpsTelemetryMatchedV1.raw_id == GpsTelemetryRawV1.id)
        .where(GpsTelemetryRawV1.recorded_at >= cutoff)
        .order_by(
            GpsTelemetryRawV1.user_id.asc(),
            GpsTelemetryRawV1.pseudo_device_id.asc(),
            GpsTelemetryRawV1.recorded_at.asc(),
            GpsTelemetryRawV1.id.asc(),
        )
    )
    if user_id is not None:
        stmt = stmt.where(GpsTelemetryRawV1.user_id == user_id)

    rows = (await db.execute(stmt)).all()

    if not rows:
        return {"trips_created": 0, "points_inserted": 0}

    stream_by_key: dict[tuple[uuid.UUID, str], list[dict[str, Any]]] = {}
    for row in rows:
        key = (row.user_id, str(row.pseudo_device_id))
        stream_by_key.setdefault(key, []).append(
            {
                "raw_id": row.id,
                "user_id": row.user_id,
                "pseudo_device_id": row.pseudo_device_id,
                "mode": str(row.mode or "voiture"),
                "recorded_at": ensure_utc(row.recorded_at),
                "lat": float(row.lat),
                "lng": float(row.lng),
                "speed_kph": float(row.speed_kph) if row.speed_kph is not None else None,
                "accuracy_m": float(row.accuracy_m) if row.accuracy_m is not None else None,
                "snapped_lat": float(row.snapped_lat) if row.snapped_lat is not None else None,
                "snapped_lng": float(row.snapped_lng) if row.snapped_lng is not None else None,
                "match_confidence": float(row.match_confidence) if row.match_confidence is not None else None,
                "segment_key": (
                    str(row.segment_key)
                    if row.segment_key
                    else segment_key_from_point(float(row.lat), float(row.lng))
                ),
                "tile_key": (
                    str(row.tile_key)
                    if row.tile_key
                    else tile_key_from_point(float(row.lat), float(row.lng))
                ),
            }
        )

    user_ids = sorted({key[0] for key in stream_by_key.keys()})
    await db.execute(
        delete(TripSessionV1).where(
            TripSessionV1.user_id.in_(user_ids),
            TripSessionV1.start_at >= cutoff,
        )
    )
    await db.flush()

    trip_rows: list[dict[str, Any]] = []
    point_rows: list[dict[str, Any]] = []
    for (user_id, pseudo_device_id), stream in stream_by_key.items():
        groups = _split_trip_stream(stream, gap_minutes=gap_minutes, min_points=min_points)
        for group in groups:
            summary = _trip_summary(group)
            trip_id = _stable_trip_id(
                user_id=user_id,
                pseudo_device_id=pseudo_device_id,
                points=group,
            )
            mode = str(group[0].get("mode") or "voiture")
            trip_rows.append(
                {
                    "trip_id": trip_id,
                    "user_id": user_id,
                    "pseudo_device_id": pseudo_device_id,
                    "mode": mode,
                    **summary,
                }
            )

            for seq, item in enumerate(group):
                point_rows.append(
                    {
                        "trip_id": trip_id,
                        "seq": seq,
                        "recorded_at": item["recorded_at"],
                        "raw_lat": item["lat"],
                        "raw_lng": item["lng"],
                        "snapped_lat": (
                            float(item["snapped_lat"])
                            if item.get("snapped_lat") is not None
                            else float(item["lat"])
                        ),
                        "snapped_lng": (
                            float(item["snapped_lng"])
                            if item.get("snapped_lng") is not None
                            else float(item["lng"])
                        ),
                        "speed_kph": item.get("speed_kph"),
                        "accuracy_m": item.get("accuracy_m"),
                        "match_confidence": item.get("match_confidence"),
                        "segment_key": item.get("segment_key"),
                        "tile_key": item.get("tile_key"),
                    }
                )

    if trip_rows:
        await db.execute(pg_insert(TripSessionV1).values(trip_rows))
    if point_rows:
        await db.execute(pg_insert(TripPointV1).values(point_rows))
    await db.commit()

    return {
        "trips_created": len(trip_rows),
        "points_inserted": len(point_rows),
    }


async def materialize_public_mobility_tiles_v2(
    db: AsyncSession,
    *,
    lookback_hours: int = 72,
    window_minutes: int = 15,
    user_id: uuid.UUID | None = None,
) -> dict[str, int]:
    _ = user_id
    effective_window = max(1, int(window_minutes))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(lookback_hours)))

    await db.execute(
        delete(PublicMobilityTileV2).where(
            PublicMobilityTileV2.window_start >= cutoff,
            PublicMobilityTileV2.window_minutes == effective_window,
        )
    )

    stmt = (
        select(
            TripPointV1.recorded_at,
            TripPointV1.tile_key,
            TripPointV1.segment_key,
            TripPointV1.speed_kph,
            TripSessionV1.mode,
            TripSessionV1.pseudo_device_id,
            TripPointV1.snapped_lat,
            TripPointV1.snapped_lng,
        )
        .join(TripSessionV1, TripSessionV1.trip_id == TripPointV1.trip_id)
        .join(UserGpsConsent, UserGpsConsent.user_id == TripSessionV1.user_id)
        .where(TripPointV1.recorded_at >= cutoff)
        .where(UserGpsConsent.private_tracking_enabled.is_(True))
        .where(UserGpsConsent.public_contribution_enabled.is_(True))
        .order_by(TripPointV1.recorded_at.asc())
        .limit(120_000)
    )
    rows = (await db.execute(stmt)).all()
    if not rows:
        await db.commit()
        return {"tiles_upserted": 0}

    grouped: dict[tuple[str, str, datetime, int, str], dict[str, Any]] = {}
    for recorded_at, tile_key, segment_key, speed_kph, mode, pseudo_device_id, snapped_lat, snapped_lng in rows:
        ts = bucket_start(ensure_utc(recorded_at), effective_window)
        mode_value = str(mode or "voiture")
        group_key = (str(tile_key), str(segment_key), ts, effective_window, mode_value)
        group = grouped.setdefault(
            group_key,
            {
                "point_count": 0.0,
                "speed_sum": 0.0,
                "speed_samples": 0.0,
                "lat_sum": 0.0,
                "lng_sum": 0.0,
                "center_samples": 0.0,
                "contributors": set(),
            },
        )
        group["point_count"] += 1.0
        group["contributors"].add(str(pseudo_device_id))
        if speed_kph is not None and float(speed_kph) > 0:
            group["speed_sum"] += float(speed_kph)
            group["speed_samples"] += 1.0
        if snapped_lat is not None and snapped_lng is not None:
            group["lat_sum"] += float(snapped_lat)
            group["lng_sum"] += float(snapped_lng)
            group["center_samples"] += 1.0

    upsert_rows: list[dict[str, Any]] = []
    for (tile_key, segment_key, window_start, window_min, mode_value), payload in grouped.items():
        center_lat = None
        center_lng = None
        if payload["center_samples"] > 0:
            center_lat = round(payload["lat_sum"] / payload["center_samples"], 6)
            center_lng = round(payload["lng_sum"] / payload["center_samples"], 6)

        upsert_rows.append(
            {
                "tile_key": tile_key,
                "segment_key": segment_key,
                "window_start": window_start,
                "window_minutes": int(window_min),
                "mode": mode_value,
                "point_count": int(payload["point_count"]),
                "contributor_count": int(len(payload["contributors"])),
                "speed_sum": round(float(payload["speed_sum"]), 6),
                "speed_samples": int(payload["speed_samples"]),
                "center_lat": center_lat,
                "center_lng": center_lng,
            }
        )

    if not upsert_rows:
        return {"tiles_upserted": 0}

    stmt_upsert = pg_insert(PublicMobilityTileV2).values(upsert_rows)
    stmt_upsert = stmt_upsert.on_conflict_do_update(
        constraint="uq_public_mobility_tiles_v2_key_window_mode",
        set_={
            "point_count": stmt_upsert.excluded.point_count,
            "contributor_count": stmt_upsert.excluded.contributor_count,
            "speed_sum": stmt_upsert.excluded.speed_sum,
            "speed_samples": stmt_upsert.excluded.speed_samples,
            "center_lat": stmt_upsert.excluded.center_lat,
            "center_lng": stmt_upsert.excluded.center_lng,
            "updated_at": datetime.now(timezone.utc),
        },
    )
    await db.execute(stmt_upsert)
    await db.commit()
    return {"tiles_upserted": len(upsert_rows)}


def trip_to_dict(trip: TripSessionV1) -> dict[str, Any]:
    origin = None
    if trip.origin_lat is not None and trip.origin_lng is not None:
        origin = {"lat": float(trip.origin_lat), "lng": float(trip.origin_lng)}

    destination = None
    if trip.destination_lat is not None and trip.destination_lng is not None:
        destination = {"lat": float(trip.destination_lat), "lng": float(trip.destination_lng)}

    return {
        "trip_id": str(trip.trip_id),
        "mode": trip.mode,
        "start_at": ensure_utc(trip.start_at).isoformat(),
        "end_at": ensure_utc(trip.end_at).isoformat(),
        "duration_s": int(float(trip.duration_s)),
        "distance_m": float(trip.distance_m),
        "stops_count": int(trip.stops_count),
        "point_count": int(trip.point_count),
        "origin": origin,
        "destination": destination,
    }


async def list_user_trips(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    cursor: str | None,
    limit: int,
    since: datetime | None = None,
    until: datetime | None = None,
    mode: str | None = None,
) -> dict[str, Any]:
    effective_limit = max(1, min(int(limit), 100))
    stmt = (
        select(TripSessionV1)
        .where(TripSessionV1.user_id == user_id)
        .order_by(TripSessionV1.start_at.desc(), TripSessionV1.trip_id.desc())
        .limit(effective_limit)
    )

    if since is not None:
        stmt = stmt.where(TripSessionV1.start_at >= ensure_utc(since))
    if until is not None:
        stmt = stmt.where(TripSessionV1.end_at <= ensure_utc(until))
    if mode:
        stmt = stmt.where(TripSessionV1.mode == str(mode))

    if cursor:
        cursor_start_at, cursor_trip_id = _decode_cursor(cursor)
        stmt = stmt.where(
            (TripSessionV1.start_at < cursor_start_at)
            | ((TripSessionV1.start_at == cursor_start_at) & (TripSessionV1.trip_id < cursor_trip_id))
        )

    trips = (await db.execute(stmt)).scalars().all()
    next_cursor = None
    if len(trips) == effective_limit:
        tail = trips[-1]
        next_cursor = _encode_cursor(tail.start_at, tail.trip_id)

    return {
        "items": [trip_to_dict(trip) for trip in trips],
        "next_cursor": next_cursor,
    }


async def get_user_trip(db: AsyncSession, *, user_id: uuid.UUID, trip_id: uuid.UUID) -> TripSessionV1:
    trip = await db.get(TripSessionV1, trip_id)
    if trip is None:
        raise AppError(ErrorCode.NOT_FOUND, "Trip not found")
    if trip.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Trip does not belong to user")
    return trip


async def get_user_trip_points(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    trip_id: uuid.UUID,
    limit: int,
) -> list[dict[str, Any]]:
    _ = await get_user_trip(db, user_id=user_id, trip_id=trip_id)
    rows = (
        await db.execute(
            select(TripPointV1)
            .where(TripPointV1.trip_id == trip_id)
            .order_by(TripPointV1.seq.asc())
            .limit(max(1, min(int(limit), 5000)))
        )
    ).scalars().all()
    return [
        {
            "seq": int(row.seq),
            "recorded_at": ensure_utc(row.recorded_at).isoformat(),
            "raw": {"lat": float(row.raw_lat), "lng": float(row.raw_lng)},
            "snapped": {"lat": float(row.snapped_lat), "lng": float(row.snapped_lng)},
            "speed_kph": float(row.speed_kph) if row.speed_kph is not None else None,
            "accuracy_m": float(row.accuracy_m) if row.accuracy_m is not None else None,
            "match_confidence": float(row.match_confidence) if row.match_confidence is not None else None,
            "segment_key": row.segment_key,
            "tile_key": row.tile_key,
        }
        for row in rows
    ]


async def list_user_map_traces(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    since: datetime | None,
    until: datetime | None,
    min_lat: float | None,
    max_lat: float | None,
    min_lng: float | None,
    max_lng: float | None,
    limit: int,
) -> dict[str, Any]:
    stmt = (
        select(TripSessionV1, TripPointV1)
        .join(TripPointV1, TripPointV1.trip_id == TripSessionV1.trip_id)
        .where(TripSessionV1.user_id == user_id)
        .order_by(TripSessionV1.start_at.asc(), TripPointV1.seq.asc())
        .limit(max(1, min(int(limit), 5000)))
    )

    if since is not None:
        stmt = stmt.where(TripPointV1.recorded_at >= ensure_utc(since))
    if until is not None:
        stmt = stmt.where(TripPointV1.recorded_at <= ensure_utc(until))
    if min_lat is not None and max_lat is not None:
        stmt = stmt.where(TripPointV1.raw_lat.between(min_lat, max_lat))
    if min_lng is not None and max_lng is not None:
        stmt = stmt.where(TripPointV1.raw_lng.between(min_lng, max_lng))

    rows = (await db.execute(stmt)).all()

    grouped: dict[uuid.UUID, dict[str, Any]] = {}
    for trip, point in rows:
        entry = grouped.setdefault(
            trip.trip_id,
            {
                "trip": trip,
                "coords": [],
                "points": [],
            },
        )
        entry["coords"].append([float(point.snapped_lng), float(point.snapped_lat)])
        entry["points"].append(
            {
                "seq": int(point.seq),
                "recorded_at": ensure_utc(point.recorded_at).isoformat(),
                "raw": {"lat": float(point.raw_lat), "lng": float(point.raw_lng)},
                "snapped": {"lat": float(point.snapped_lat), "lng": float(point.snapped_lng)},
                "speed_kph": float(point.speed_kph) if point.speed_kph is not None else None,
                "accuracy_m": float(point.accuracy_m) if point.accuracy_m is not None else None,
                "match_confidence": float(point.match_confidence) if point.match_confidence is not None else None,
                "segment_key": point.segment_key,
                "tile_key": point.tile_key,
                "bucket_start": bucket_start(ensure_utc(point.recorded_at), 15).isoformat(),
            }
        )

    features = []
    for trip_id, payload in grouped.items():
        trip = payload["trip"]
        features.append(
            {
                "type": "Feature",
                "id": str(trip_id),
                "geometry": {
                    "type": "LineString",
                    "coordinates": payload["coords"],
                },
                "properties": {
                    "trip_id": str(trip_id),
                    "mode": trip.mode,
                    "start_at": ensure_utc(trip.start_at).isoformat(),
                    "end_at": ensure_utc(trip.end_at).isoformat(),
                    "point_count": int(trip.point_count),
                    "distance_m": float(trip.distance_m),
                    "stops_count": int(trip.stops_count),
                    "points": payload["points"],
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "features": features,
        "count": len(features),
    }
