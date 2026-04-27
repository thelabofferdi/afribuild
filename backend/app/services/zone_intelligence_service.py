"""Zone Intelligence — rich analytics per geographic area.

Provides statistics, trends, safety scores, and top contributors
for a given bounding box or radius.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contribution import Contribution, ContributionStatus
from app.models.traffic import IncidentEvent
from app.models.verification import VerificationSummary

SAFETY_CATEGORY_WEIGHTS: dict[str, float] = {
    "incident": -0.20,
    "accident": -0.30,
    "flood": -0.25,
    "pothole": -0.10,
    "obstruction": -0.10,
    "lighting": -0.05,
    "road_quality": -0.08,
    "transport": 0.05,
    "infrastructure": 0.05,
    "amenity": 0.03,
}


async def get_zone_stats(
    db: AsyncSession,
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    since_hours: int = 168,
) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    base_filter = [
        Contribution.status == ContributionStatus.published,
        Contribution.published_at.is_not(None),
        Contribution.lat.is_not(None),
        Contribution.lng.is_not(None),
        Contribution.lat.between(min_lat, max_lat),
        Contribution.lng.between(min_lng, max_lng),
    ]

    # Total contributions in zone
    total_count = (
        await db.execute(
            select(func.count(Contribution.id)).where(*base_filter)
        )
    ).scalar() or 0

    # Recent contributions
    recent_count = (
        await db.execute(
            select(func.count(Contribution.id)).where(
                *base_filter,
                Contribution.published_at >= cutoff,
            )
        )
    ).scalar() or 0

    # Category breakdown
    category_rows = (
        await db.execute(
            select(
                Contribution.category,
                func.count(Contribution.id).label("cnt"),
            )
            .where(*base_filter, Contribution.published_at >= cutoff)
            .group_by(Contribution.category)
            .order_by(func.count(Contribution.id).desc())
        )
    ).all()

    categories = {r.category: r.cnt for r in category_rows}

    # Top contributors
    top_contributors = (
        await db.execute(
            select(
                Contribution.author_id,
                func.count(Contribution.id).label("cnt"),
            )
            .where(*base_filter, Contribution.published_at >= cutoff)
            .group_by(Contribution.author_id)
            .order_by(func.count(Contribution.id).desc())
            .limit(10)
        )
    ).all()

    # Weekly trend (last 4 weeks)
    four_weeks_ago = datetime.now(timezone.utc) - timedelta(weeks=4)
    week_bucket = func.date_trunc("week", Contribution.published_at)
    weekly_rows = (
        await db.execute(
            select(
                week_bucket.label("week"),
                func.count(Contribution.id).label("cnt"),
            )
            .where(*base_filter, Contribution.published_at >= four_weeks_ago)
            .group_by(week_bucket)
            .order_by(week_bucket.asc())
        )
    ).all()

    weekly_trend = [
        {
            "week": r.week.isoformat() if r.week else None,
            "count": r.cnt,
        }
        for r in weekly_rows
    ]

    # Safety score
    safety_score = _compute_safety_score(categories, recent_count)

    # Incidents in zone
    incident_count = (
        await db.execute(
            select(func.count(IncidentEvent.id)).where(
                IncidentEvent.lat.is_not(None),
                IncidentEvent.lng.is_not(None),
                IncidentEvent.lat.between(min_lat, max_lat),
                IncidentEvent.lng.between(min_lng, max_lng),
                IncidentEvent.event_at >= cutoff,
            )
        )
    ).scalar() or 0

    # Verified contributions ratio
    verified_count = 0
    if recent_count > 0:
        verified_ids = (
            await db.execute(
                select(func.count(VerificationSummary.contribution_id)).where(
                    VerificationSummary.auto_published.is_(True),
                )
            )
        ).scalar() or 0
        verified_count = verified_ids

    trend_direction = _compute_trend(weekly_trend)

    return {
        "zone": {
            "min_lat": min_lat,
            "max_lat": max_lat,
            "min_lng": min_lng,
            "max_lng": max_lng,
        },
        "stats": {
            "total_contributions": total_count,
            "recent_contributions": recent_count,
            "incident_count": incident_count,
            "verified_count": verified_count,
            "since_hours": since_hours,
        },
        "categories": categories,
        "safety_score": round(safety_score, 2),
        "safety_level": _safety_level(safety_score),
        "trend": {
            "direction": trend_direction,
            "weekly": weekly_trend,
        },
        "top_contributors": [
            {"user_id": str(r.author_id), "contributions": r.cnt}
            for r in top_contributors
        ],
    }


def _compute_safety_score(
    categories: dict[str, int], total: int
) -> float:
    if total == 0:
        return 75.0

    base = 80.0
    for category, count in categories.items():
        weight = SAFETY_CATEGORY_WEIGHTS.get(category.lower(), 0.0)
        impact = weight * min(count, 50) * (100.0 / max(total, 1))
        base += impact

    return max(0.0, min(100.0, base))


def _safety_level(score: float) -> str:
    if score >= 75:
        return "good"
    if score >= 50:
        return "moderate"
    if score >= 25:
        return "caution"
    return "danger"


def _compute_trend(weekly: list[dict[str, Any]]) -> str:
    if len(weekly) < 2:
        return "stable"

    recent = weekly[-1]["count"]
    previous = weekly[-2]["count"]

    if recent > previous * 1.2:
        return "increasing"
    if recent < previous * 0.8:
        return "decreasing"
    return "stable"
