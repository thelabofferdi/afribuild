"""Notification centre — list, mark-read, preferences."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.services.notification_service import (
    count_unread,
    get_preferences,
    list_notifications,
    mark_read,
    update_preference,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


class MarkReadRequest(BaseModel):
    notification_ids: list[str] = Field(default_factory=list)
    mark_all: bool = False


class UpdatePreferenceRequest(BaseModel):
    category: str
    enabled: bool


@router.get("", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def notif_list(
    request: Request,
    unread_only: bool = Query(False),
    category: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(
        data=await list_notifications(
            db,
            user_id=user.id,
            unread_only=unread_only,
            category=category,
            limit=limit,
            offset=offset,
        )
    )


@router.get("/unread-count", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def notif_unread_count(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await count_unread(db, user_id=user.id))


@router.post("/mark-read", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def notif_mark_read(
    request: Request,
    body: MarkReadRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await mark_read(
        db,
        user_id=user.id,
        notification_ids=body.notification_ids,
        mark_all=body.mark_all,
    )
    await db.commit()
    return ApiResponse(data=result)


@router.get("/preferences", response_model=ApiResponse[list])
@limiter.limit("30/minute")
async def notif_preferences(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await get_preferences(db, user_id=user.id))


@router.put("/preferences", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def notif_update_preference(
    request: Request,
    body: UpdatePreferenceRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await update_preference(
        db, user_id=user.id, category=body.category, enabled=body.enabled
    )
    await db.commit()
    return ApiResponse(data=result)
