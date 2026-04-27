"""Favorite routes & recurring trip detection."""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.favorite_routes import FavoriteRoute, RecurringTrip

PROXIMITY_DEG = 0.003  # ~300 m
RECURRING_THRESHOLD = 3  # trips with same O-D >= 3 → recurring


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6_371_000
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    )
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ── Favorite routes CRUD ─────────────────────────────────────────────


async def create_favorite_route(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    name: str,
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    mode: str = "voiture",
    origin_label: str | None = None,
    dest_label: str | None = None,
) -> dict[str, Any]:
    route = FavoriteRoute(
        user_id=user_id,
        name=name,
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        origin_label=origin_label,
        dest_lat=dest_lat,
        dest_lng=dest_lng,
        dest_label=dest_label,
        mode=mode,
    )
    db.add(route)
    await db.flush()
    return _route_to_dict(route)


async def list_favorite_routes(
    db: AsyncSession, *, user_id: uuid.UUID, limit: int = 50
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(FavoriteRoute)
            .where(FavoriteRoute.user_id == user_id)
            .order_by(FavoriteRoute.usage_count.desc(), FavoriteRoute.created_at.desc())
            .limit(limit)
        )
    ).scalars().all()

    return {
        "items": [_route_to_dict(r) for r in rows],
        "meta": {"count": len(rows)},
    }


async def use_favorite_route(
    db: AsyncSession, *, user_id: uuid.UUID, route_id: uuid.UUID
) -> dict[str, Any]:
    """Increment usage counter and update last_used_at."""
    route = await db.get(FavoriteRoute, route_id)
    if not route or route.user_id != user_id:
        raise AppError(ErrorCode.NOT_FOUND, "Favorite route not found")

    route.usage_count += 1
    route.last_used_at = datetime.now(timezone.utc)
    await db.flush()
    return _route_to_dict(route)


async def delete_favorite_route(
    db: AsyncSession, *, user_id: uuid.UUID, route_id: uuid.UUID
) -> dict[str, Any]:
    route = await db.get(FavoriteRoute, route_id)
    if not route or route.user_id != user_id:
        raise AppError(ErrorCode.NOT_FOUND, "Favorite route not found")

    await db.delete(route)
    await db.flush()
    return {"deleted": True, "id": str(route_id)}


def _route_to_dict(r: FavoriteRoute) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "name": r.name,
        "origin": {"lat": r.origin_lat, "lng": r.origin_lng, "label": r.origin_label},
        "destination": {"lat": r.dest_lat, "lng": r.dest_lng, "label": r.dest_label},
        "mode": r.mode,
        "usage_count": r.usage_count,
        "avg_duration_s": r.avg_duration_s,
        "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
        "created_at": r.created_at.isoformat(),
    }


# ── Recurring trip detection ─────────────────────────────────────────


async def detect_recurring_trips(
    db: AsyncSession, *, user_id: uuid.UUID
) -> dict[str, Any]:
    """Scan navigation sessions and detect recurring O-D patterns.

    Groups completed navigation sessions by proximity of origin and
    destination. If a pair has been navigated >= RECURRING_THRESHOLD
    times, it is flagged as recurring.
    """
    from app.models.privacy import NavigationSessionV1

    sessions = (
        await db.execute(
            select(NavigationSessionV1)
            .where(
                NavigationSessionV1.user_id == user_id,
                NavigationSessionV1.status == "arrived",
            )
            .order_by(NavigationSessionV1.started_at.desc())
            .limit(200)
        )
    ).scalars().all()

    # Group by proximity
    clusters: list[dict[str, Any]] = []
    for session in sessions:
        origin = session.origin or {}
        dest = session.destination or {}
        o_lat = float(origin.get("lat", 0))
        o_lng = float(origin.get("lng", 0))
        d_lat = float(dest.get("lat", 0))
        d_lng = float(dest.get("lng", 0))

        matched = False
        for cluster in clusters:
            if (
                abs(cluster["origin_lat"] - o_lat) < PROXIMITY_DEG
                and abs(cluster["origin_lng"] - o_lng) < PROXIMITY_DEG
                and abs(cluster["dest_lat"] - d_lat) < PROXIMITY_DEG
                and abs(cluster["dest_lng"] - d_lng) < PROXIMITY_DEG
            ):
                cluster["count"] += 1
                if session.route_duration_s:
                    cluster["durations"].append(session.route_duration_s)
                matched = True
                break

        if not matched:
            clusters.append({
                "origin_lat": o_lat,
                "origin_lng": o_lng,
                "dest_lat": d_lat,
                "dest_lng": d_lng,
                "count": 1,
                "durations": [session.route_duration_s] if session.route_duration_s else [],
                "mode": session.route_mode or "voiture",
            })

    recurring = []
    for cluster in clusters:
        if cluster["count"] >= RECURRING_THRESHOLD:
            avg_dur = (
                sum(cluster["durations"]) / len(cluster["durations"])
                if cluster["durations"]
                else None
            )

            # Upsert into recurring_trips
            existing = (
                await db.execute(
                    select(RecurringTrip).where(
                        RecurringTrip.user_id == user_id,
                        RecurringTrip.origin_lat.between(
                            cluster["origin_lat"] - PROXIMITY_DEG,
                            cluster["origin_lat"] + PROXIMITY_DEG,
                        ),
                        RecurringTrip.dest_lat.between(
                            cluster["dest_lat"] - PROXIMITY_DEG,
                            cluster["dest_lat"] + PROXIMITY_DEG,
                        ),
                    )
                )
            ).scalar_one_or_none()

            if existing is None:
                trip = RecurringTrip(
                    user_id=user_id,
                    origin_lat=cluster["origin_lat"],
                    origin_lng=cluster["origin_lng"],
                    dest_lat=cluster["dest_lat"],
                    dest_lng=cluster["dest_lng"],
                    mode=cluster["mode"],
                    occurrence_count=cluster["count"],
                    avg_duration_s=avg_dur,
                )
                db.add(trip)
            else:
                existing.occurrence_count = cluster["count"]
                existing.avg_duration_s = avg_dur
                existing.last_occurrence_at = datetime.now(timezone.utc)

            recurring.append({
                "origin": {"lat": cluster["origin_lat"], "lng": cluster["origin_lng"]},
                "destination": {"lat": cluster["dest_lat"], "lng": cluster["dest_lng"]},
                "count": cluster["count"],
                "avg_duration_s": round(avg_dur, 1) if avg_dur else None,
                "mode": cluster["mode"],
            })

    await db.flush()
    return {"recurring_trips": recurring, "meta": {"total": len(recurring)}}


async def list_recurring_trips(
    db: AsyncSession, *, user_id: uuid.UUID, limit: int = 20
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(RecurringTrip)
            .where(RecurringTrip.user_id == user_id)
            .order_by(RecurringTrip.occurrence_count.desc())
            .limit(limit)
        )
    ).scalars().all()

    items = [
        {
            "id": str(t.id),
            "origin": {"lat": t.origin_lat, "lng": t.origin_lng, "label": t.origin_label},
            "destination": {"lat": t.dest_lat, "lng": t.dest_lng, "label": t.dest_label},
            "mode": t.mode,
            "occurrence_count": t.occurrence_count,
            "avg_duration_s": t.avg_duration_s,
            "typical_departure": t.typical_departure,
            "detected_at": t.detected_at.isoformat(),
        }
        for t in rows
    ]

    return {"items": items, "meta": {"count": len(items)}}


async def promote_recurring_to_favorite(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    recurring_trip_id: uuid.UUID,
    name: str,
) -> dict[str, Any]:
    """Convert a detected recurring trip into a named favorite route."""
    trip = await db.get(RecurringTrip, recurring_trip_id)
    if not trip or trip.user_id != user_id:
        raise AppError(ErrorCode.NOT_FOUND, "Recurring trip not found")

    return await create_favorite_route(
        db,
        user_id=user_id,
        name=name,
        origin_lat=trip.origin_lat,
        origin_lng=trip.origin_lng,
        origin_label=trip.origin_label,
        dest_lat=trip.dest_lat,
        dest_lng=trip.dest_lng,
        dest_label=trip.dest_label,
        mode=trip.mode,
    )
