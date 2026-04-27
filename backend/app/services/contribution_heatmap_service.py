"""Contribution density heatmap — visual density by category with time filtering."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contribution import Contribution, ContributionStatus

HEATMAP_CELL_SIZE = 0.005  # ~500m grid cells


def _cell_key(lat: float, lng: float, cell_size: float) -> tuple[int, int]:
    return (
        int(math.floor(lat / cell_size)),
        int(math.floor(lng / cell_size)),
    )


async def compute_contribution_heatmap(
    db: AsyncSession,
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    category: str | None = None,
    since_hours: int = 168,
    cell_size: float | None = None,
    limit: int = 2000,
) -> dict[str, Any]:
    effective_cell_size = cell_size or HEATMAP_CELL_SIZE
    cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    base_filter = [
        Contribution.status == ContributionStatus.published,
        Contribution.published_at.is_not(None),
        Contribution.lat.is_not(None),
        Contribution.lng.is_not(None),
        Contribution.lat.between(min_lat, max_lat),
        Contribution.lng.between(min_lng, max_lng),
        Contribution.published_at >= cutoff,
    ]

    if category:
        base_filter.append(Contribution.category == category)

    rows = (
        await db.execute(
            select(
                Contribution.lat,
                Contribution.lng,
                Contribution.category,
            )
            .where(*base_filter)
            .limit(limit)
        )
    ).all()

    grid: dict[tuple[int, int], dict[str, Any]] = {}

    for r in rows:
        key = _cell_key(float(r.lat), float(r.lng), effective_cell_size)
        if key not in grid:
            grid[key] = {
                "lat_sum": 0.0,
                "lng_sum": 0.0,
                "count": 0,
                "categories": defaultdict(int),
            }
        cell = grid[key]
        cell["lat_sum"] += float(r.lat)
        cell["lng_sum"] += float(r.lng)
        cell["count"] += 1
        cell["categories"][r.category or "other"] += 1

    max_intensity = max((c["count"] for c in grid.values()), default=1)

    cells = []
    for key, cell in grid.items():
        count = cell["count"]
        center_lat = cell["lat_sum"] / count
        center_lng = cell["lng_sum"] / count
        intensity = count / max_intensity

        sorted_cats = sorted(
            cell["categories"].items(), key=lambda x: x[1], reverse=True
        )

        cells.append({
            "lat": round(center_lat, 6),
            "lng": round(center_lng, 6),
            "count": count,
            "intensity": round(intensity, 3),
            "dominant_category": sorted_cats[0][0] if sorted_cats else "other",
            "categories": dict(sorted_cats[:5]),
        })

    cells.sort(key=lambda c: c["count"], reverse=True)

    return {
        "cells": cells,
        "meta": {
            "total_points": len(rows),
            "total_cells": len(cells),
            "max_intensity": max_intensity,
            "cell_size_deg": effective_cell_size,
            "since_hours": since_hours,
            "category_filter": category,
        },
    }


async def get_category_summary(
    db: AsyncSession,
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    since_hours: int = 168,
) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=since_hours)

    rows = (
        await db.execute(
            select(
                Contribution.category,
                func.count(Contribution.id).label("cnt"),
            )
            .where(
                Contribution.status == ContributionStatus.published,
                Contribution.published_at.is_not(None),
                Contribution.lat.is_not(None),
                Contribution.lng.is_not(None),
                Contribution.lat.between(min_lat, max_lat),
                Contribution.lng.between(min_lng, max_lng),
                Contribution.published_at >= cutoff,
            )
            .group_by(Contribution.category)
            .order_by(func.count(Contribution.id).desc())
        )
    ).all()

    total = sum(r.cnt for r in rows)

    return {
        "categories": [
            {
                "category": r.category,
                "count": r.cnt,
                "percentage": round(r.cnt / total * 100, 1) if total > 0 else 0.0,
            }
            for r in rows
        ],
        "total": total,
        "since_hours": since_hours,
    }
