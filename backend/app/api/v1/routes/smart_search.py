"""Smart search — trending, contextual suggestions, popular nearby."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_optional_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.services.smart_search_service import (
    get_contextual_suggestions,
    get_popular_nearby,
    get_trending_searches,
)

router = APIRouter(prefix="/search", tags=["smart-search"])


@router.get("/trending", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def search_trending(
    request: Request,
    lat: float | None = Query(None),
    lng: float | None = Query(None),
    since_hours: int = Query(168, ge=1, le=720),
    limit: int = Query(10, ge=1, le=50),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    return ApiResponse(
        data=await get_trending_searches(
            db, lat=lat, lng=lng, since_hours=since_hours, limit=limit
        )
    )


@router.get("/suggestions", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def search_suggestions(
    request: Request,
    lat: float | None = Query(None),
    lng: float | None = Query(None),
    hour: int | None = Query(None, ge=0, le=23),
    limit: int = Query(10, ge=1, le=20),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    return ApiResponse(
        data=await get_contextual_suggestions(
            db, lat=lat, lng=lng, hour=hour, limit=limit
        )
    )


@router.get("/popular-nearby", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def search_popular_nearby(
    request: Request,
    lat: float = Query(...),
    lng: float = Query(...),
    radius_deg: float = Query(0.03, ge=0.001, le=0.5),
    since_hours: int = Query(168, ge=1, le=720),
    limit: int = Query(20, ge=1, le=100),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    return ApiResponse(
        data=await get_popular_nearby(
            db, lat=lat, lng=lng, radius_deg=radius_deg, since_hours=since_hours, limit=limit
        )
    )
