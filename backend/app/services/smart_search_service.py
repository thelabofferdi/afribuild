"""Smart search — trending searches, contextual suggestions, popular categories."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contribution import Contribution, ContributionStatus

# Time-based suggestion categories
TIME_SUGGESTIONS: dict[str, list[str]] = {
    "morning": ["boulangerie", "station-service", "pharmacie", "cafe"],
    "lunch": ["restaurant", "maquis", "fast-food", "buvette"],
    "afternoon": ["banque", "poste", "supermarche", "marche"],
    "evening": ["restaurant", "pharmacie", "hopital", "station-service"],
    "night": ["pharmacie", "hopital", "police", "station-service"],
}


def _time_slot(hour: int) -> str:
    if 5 <= hour < 11:
        return "morning"
    if 11 <= hour < 14:
        return "lunch"
    if 14 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


async def get_trending_searches(
    db: AsyncSession,
    *,
    lat: float | None = None,
    lng: float | None = None,
    radius_deg: float = 0.05,
    since_hours: int = 168,
    limit: int = 10,
) -> dict[str, Any]:
    """Top contribution categories in an area — proxy for trending searches."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    filters = [
        Contribution.status == ContributionStatus.published,
        Contribution.published_at >= cutoff,
    ]

    if lat is not None and lng is not None:
        filters.extend([
            Contribution.lat.is_not(None),
            Contribution.lng.is_not(None),
            Contribution.lat.between(lat - radius_deg, lat + radius_deg),
            Contribution.lng.between(lng - radius_deg, lng + radius_deg),
        ])

    rows = (
        await db.execute(
            select(Contribution.category, func.count(Contribution.id).label("cnt"))
            .where(*filters)
            .group_by(Contribution.category)
            .order_by(func.count(Contribution.id).desc())
            .limit(limit)
        )
    ).all()

    items = [
        {"category": cat, "count": int(cnt), "rank": idx + 1}
        for idx, (cat, cnt) in enumerate(rows)
    ]

    return {"items": items, "meta": {"since_hours": since_hours, "limit": limit}}


async def get_contextual_suggestions(
    db: AsyncSession,
    *,
    lat: float | None = None,
    lng: float | None = None,
    hour: int | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Suggestions based on time-of-day and local popularity."""
    now = datetime.now(timezone.utc)
    current_hour = hour if hour is not None else now.hour
    slot = _time_slot(current_hour)
    time_cats = TIME_SUGGESTIONS.get(slot, [])

    # Also get locally popular categories
    local_popular: list[str] = []
    if lat is not None and lng is not None:
        cutoff = now - timedelta(hours=72)
        rows = (
            await db.execute(
                select(Contribution.category, func.count(Contribution.id))
                .where(
                    Contribution.status == ContributionStatus.published,
                    Contribution.published_at >= cutoff,
                    Contribution.lat.is_not(None),
                    Contribution.lng.is_not(None),
                    Contribution.lat.between(lat - 0.02, lat + 0.02),
                    Contribution.lng.between(lng - 0.02, lng + 0.02),
                )
                .group_by(Contribution.category)
                .order_by(func.count(Contribution.id).desc())
                .limit(5)
            )
        ).all()
        local_popular = [cat for cat, _ in rows]

    # Merge: time-based first, then local, deduplicated
    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    for cat in time_cats + local_popular:
        if cat not in seen and len(merged) < limit:
            seen.add(cat)
            merged.append({"category": cat, "source": "time" if cat in time_cats else "local"})

    return {
        "time_slot": slot,
        "hour": current_hour,
        "suggestions": merged,
    }


async def get_popular_nearby(
    db: AsyncSession,
    *,
    lat: float,
    lng: float,
    radius_deg: float = 0.03,
    since_hours: int = 168,
    limit: int = 20,
) -> dict[str, Any]:
    """Most reported places/contributions nearby — 'hot spots'."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    rows = (
        await db.execute(
            select(Contribution)
            .where(
                Contribution.status == ContributionStatus.published,
                Contribution.published_at >= cutoff,
                Contribution.lat.is_not(None),
                Contribution.lng.is_not(None),
                Contribution.lat.between(lat - radius_deg, lat + radius_deg),
                Contribution.lng.between(lng - radius_deg, lng + radius_deg),
            )
            .order_by(Contribution.published_at.desc())
            .limit(limit)
        )
    ).scalars().all()

    items = [
        {
            "id": str(c.id),
            "title": c.title,
            "category": c.category,
            "lat": c.lat,
            "lng": c.lng,
            "published_at": c.published_at.isoformat() if c.published_at else None,
        }
        for c in rows
    ]

    return {
        "items": items,
        "meta": {"lat": lat, "lng": lng, "radius_deg": radius_deg, "count": len(items)},
    }
