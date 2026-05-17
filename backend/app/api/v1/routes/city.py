from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_role
from app.core.exceptions import AppError
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.contribution import Contribution
from app.models.user import User, UserRole


router = APIRouter(prefix="/city", tags=["city"])


@router.get("/reports/summary", response_model=ApiResponse[dict])
async def city_reports_summary(
    min_lat: float | None = Query(None),
    max_lat: float | None = Query(None),
    min_lng: float | None = Query(None),
    max_lng: float | None = Query(None),
    limit: int = Query(1000, ge=1, le=5000),
    city_user: User = Depends(require_role(UserRole.moderator, UserRole.admin)),
    db: AsyncSession = Depends(get_db),
):
    _ = city_user
    if any(value is not None for value in (min_lat, max_lat, min_lng, max_lng)):
        if None in (min_lat, max_lat, min_lng, max_lng) or min_lat > max_lat or min_lng > max_lng:
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox")

    stmt = select(Contribution).order_by(Contribution.created_at.desc()).limit(limit)
    if min_lat is not None:
        stmt = stmt.where(
            Contribution.lat.is_not(None),
            Contribution.lng.is_not(None),
            Contribution.lat.between(min_lat, max_lat),
            Contribution.lng.between(min_lng, max_lng),
        )

    rows = (await db.execute(stmt)).scalars().all()

    by_category: dict[str, int] = {}
    by_status: dict[str, int] = {}
    suspect_count = 0
    for row in rows:
        category = str(row.category or "unknown").strip() or "unknown"
        status = row.status.value if hasattr(row.status, "value") else str(row.status)
        by_category[category] = by_category.get(category, 0) + 1
        by_status[status] = by_status.get(status, 0) + 1
        if float(row.spam_risk or 0.0) >= 0.7:
            suspect_count += 1

    return ApiResponse(
        data={
            "total": len(rows),
            "suspect_count": suspect_count,
            "by_category": [
                {"category": key, "count": value}
                for key, value in sorted(by_category.items(), key=lambda item: item[0])
            ],
            "by_status": [
                {"status": key, "count": value}
                for key, value in sorted(by_status.items(), key=lambda item: item[0])
            ],
        }
    )
