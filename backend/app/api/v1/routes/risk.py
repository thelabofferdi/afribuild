from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_optional_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.user import User
from app.services.risk_zone_service import compute_risk_zones
from app.services.route_risk_service import compute_segment_passability

router = APIRouter(prefix="/risk", tags=["risk"])


@router.get("/zones", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def list_risk_zones(
    request: Request,
    min_lat: float = Query(...),
    max_lat: float = Query(...),
    min_lng: float = Query(...),
    max_lng: float = Query(...),
    since_hours: int = Query(24, ge=1, le=168),
    mode: Literal["moto", "voiture", "pieton"] = Query("voiture"),
    limit: int = Query(100, ge=1, le=500),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)

    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    data = await compute_risk_zones(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        since_hours=since_hours,
        mode=mode,
        limit=limit,
    )
    return ApiResponse(data=data)


@router.get("/segment-passability", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def get_segment_passability(
    request: Request,
    segment_key: str = Query(..., min_length=3, max_length=255),
    lookback_hours: int = Query(24, ge=1, le=168),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    if not (segment_key.startswith("seg:") or segment_key.startswith("tile:")):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "segment_key doit commencer par 'seg:' ou 'tile:'",
        )
    data = await compute_segment_passability(db, segment_key, lookback_hours)
    return ApiResponse(data=data)
