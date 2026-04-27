from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_optional_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.services.gamification_service import (
    get_active_missions,
    get_leaderboard,
    get_user_profile,
    get_xp_history,
)

router = APIRouter(prefix="/gamification", tags=["gamification"])


@router.get("/profile", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def my_gamification_profile(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    profile = await get_user_profile(db, user.id)
    return ApiResponse(data=profile)


@router.get("/xp/history", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def xp_history(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    items = await get_xp_history(db, user.id, limit=limit)
    return ApiResponse(data={"items": items, "meta": {"count": len(items)}})


@router.get("/leaderboard", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def leaderboard(
    request: Request,
    period: str = Query("all_time", pattern="^(all_time|weekly)$"),
    limit: int = Query(20, ge=1, le=100),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    entries = await get_leaderboard(db, limit=limit, period=period)
    return ApiResponse(data={"items": entries, "period": period})


@router.get("/missions", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def active_missions(
    request: Request,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    user_id = user.id if user else None
    missions = await get_active_missions(db, user_id=user_id)
    return ApiResponse(data={"items": missions, "meta": {"count": len(missions)}})
