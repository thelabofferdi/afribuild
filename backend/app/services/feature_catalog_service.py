from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.contribution import Contribution, ContributionStatus


def parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 4:
        raise AppError(ErrorCode.VALIDATION_ERROR, "bbox must be 'min_lng,min_lat,max_lng,max_lat'")

    try:
        min_lng, min_lat, max_lng, max_lat = [float(part) for part in parts]
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "bbox contains invalid coordinates") from exc

    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    return min_lng, min_lat, max_lng, max_lat


async def build_feature_collection(
    db: AsyncSession,
    *,
    bbox: str,
    category: str | None,
    limit: int,
) -> dict:
    min_lng, min_lat, max_lng, max_lat = parse_bbox(bbox)

    stmt = (
        select(Contribution)
        .where(
            Contribution.status == ContributionStatus.published,
            Contribution.published_at.is_not(None),
            Contribution.lat.is_not(None),
            Contribution.lng.is_not(None),
            Contribution.lat.between(min_lat, max_lat),
            Contribution.lng.between(min_lng, max_lng),
        )
        .order_by(Contribution.published_at.desc(), Contribution.id.desc())
        .limit(limit)
    )

    if category:
        stmt = stmt.where(Contribution.category == category)

    rows = (await db.execute(stmt)).scalars().all()
    features = [
        {
            "type": "Feature",
            "id": str(row.id),
            "geometry": {
                "type": "Point",
                "coordinates": [float(row.lng), float(row.lat)],
            },
            "properties": {
                "title": row.title,
                "category": row.category,
                "quality_score": row.quality_score,
                "published_at": row.published_at.astimezone(timezone.utc).isoformat() if row.published_at else None,
            },
        }
        for row in rows
        if row.lat is not None and row.lng is not None
    ]

    return {
        "type": "FeatureCollection",
        "bbox": [min_lng, min_lat, max_lng, max_lat],
        "features": features,
        "count": len(features),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "contributions.published",
    }
