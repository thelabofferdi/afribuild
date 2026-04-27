"""Smart spatial clustering for map contributions.

Groups nearby contributions into clusters based on zoom level,
returning cluster centers with counts and dominant categories.
Uses a grid-based approach (geohash-like) for fast O(n) clustering.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contribution import Contribution, ContributionStatus

# Grid cell size in degrees per zoom level (approximate)
ZOOM_CELL_SIZES: dict[int, float] = {
    1: 40.0,
    2: 20.0,
    3: 10.0,
    4: 5.0,
    5: 2.5,
    6: 1.25,
    7: 0.625,
    8: 0.3,
    9: 0.15,
    10: 0.08,
    11: 0.04,
    12: 0.02,
    13: 0.01,
    14: 0.005,
    15: 0.0025,
    16: 0.00125,
    17: 0.0006,
    18: 0.0003,
}

NO_CLUSTER_ZOOM = 15


def _cell_size_for_zoom(zoom: int) -> float:
    if zoom in ZOOM_CELL_SIZES:
        return ZOOM_CELL_SIZES[zoom]
    if zoom < 1:
        return 40.0
    return 0.0003


def _grid_key(lat: float, lng: float, cell_size: float) -> tuple[int, int]:
    return (
        int(math.floor(lat / cell_size)),
        int(math.floor(lng / cell_size)),
    )


async def cluster_contributions(
    db: AsyncSession,
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    zoom: int = 12,
    category: str | None = None,
    since_hours: int | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    stmt = (
        select(
            Contribution.id,
            Contribution.lat,
            Contribution.lng,
            Contribution.category,
            Contribution.title,
            Contribution.published_at,
        )
        .where(
            Contribution.status == ContributionStatus.published,
            Contribution.published_at.is_not(None),
            Contribution.lat.is_not(None),
            Contribution.lng.is_not(None),
            Contribution.lat.between(min_lat, max_lat),
            Contribution.lng.between(min_lng, max_lng),
        )
        .order_by(Contribution.published_at.desc())
        .limit(limit)
    )

    if category:
        stmt = stmt.where(Contribution.category == category)

    if since_hours is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)
        stmt = stmt.where(Contribution.published_at >= cutoff)

    rows = (await db.execute(stmt)).all()

    if zoom >= NO_CLUSTER_ZOOM:
        items = [
            {
                "type": "point",
                "id": str(r.id),
                "lat": float(r.lat),
                "lng": float(r.lng),
                "category": r.category,
                "title": r.title,
                "published_at": r.published_at.isoformat() if r.published_at else None,
            }
            for r in rows
        ]
        return {
            "type": "points",
            "items": items,
            "meta": {
                "count": len(items),
                "zoom": zoom,
                "clustered": False,
            },
        }

    cell_size = _cell_size_for_zoom(zoom)
    grid: dict[tuple[int, int], list[Any]] = defaultdict(list)

    for r in rows:
        key = _grid_key(float(r.lat), float(r.lng), cell_size)
        grid[key].append(r)

    clusters = []
    for cell_key, points in grid.items():
        count = len(points)
        avg_lat = sum(float(p.lat) for p in points) / count
        avg_lng = sum(float(p.lng) for p in points) / count

        category_counts: dict[str, int] = defaultdict(int)
        for p in points:
            category_counts[p.category or "other"] += 1

        sorted_categories = sorted(
            category_counts.items(), key=lambda x: x[1], reverse=True
        )

        if count == 1:
            p = points[0]
            clusters.append({
                "type": "point",
                "id": str(p.id),
                "lat": float(p.lat),
                "lng": float(p.lng),
                "category": p.category,
                "title": p.title,
                "published_at": p.published_at.isoformat() if p.published_at else None,
            })
        else:
            clusters.append({
                "type": "cluster",
                "lat": round(avg_lat, 6),
                "lng": round(avg_lng, 6),
                "count": count,
                "dominant_category": sorted_categories[0][0],
                "categories": {cat: cnt for cat, cnt in sorted_categories[:5]},
                "expansion_zoom": min(zoom + 2, 18),
            })

    clusters.sort(key=lambda c: c.get("count", 1), reverse=True)

    return {
        "type": "clusters",
        "items": clusters,
        "meta": {
            "count": len(clusters),
            "total_points": len(rows),
            "zoom": zoom,
            "clustered": True,
            "cell_size_deg": cell_size,
        },
    }
