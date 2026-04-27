from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.schemas.spatial_context import (
    ContextPrewarmOut,
    ContextPrewarmRequest,
    NavigationCuesOut,
    RouteContextOut,
)
from app.services.spatial_context_service import get_context, get_context_cues, prewarm_context

router = APIRouter(prefix="/context", tags=["spatial-context"])


@router.post("/prewarm", response_model=ApiResponse[ContextPrewarmOut])
@limiter.limit("40/minute")
async def context_prewarm(
    request: Request,
    body: ContextPrewarmRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await prewarm_context(
        db,
        origin=body.origin.model_dump() if body.origin is not None else None,
        destination=body.destination.model_dump() if body.destination is not None else None,
        mode=body.mode,
        session_id=body.session_id,
        user_id=user.id,
        corridor_radius_m=body.corridor_radius_m,
    )
    return ApiResponse(data=ContextPrewarmOut.model_validate(result))


@router.post("/from-session/{session_id}/prewarm", response_model=ApiResponse[ContextPrewarmOut])
@limiter.limit("40/minute")
async def context_prewarm_from_session(
    request: Request,
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await prewarm_context(db, session_id=session_id, user_id=user.id)
    return ApiResponse(data=ContextPrewarmOut.model_validate(result))


@router.get("/{context_id}", response_model=ApiResponse[RouteContextOut])
@limiter.limit("60/minute")
async def context_get(
    request: Request,
    context_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    result = await get_context(db, context_id=context_id)
    return ApiResponse(data=RouteContextOut.model_validate(result))


@router.get("/{context_id}/cues", response_model=ApiResponse[NavigationCuesOut])
@limiter.limit("60/minute")
async def context_get_cues(
    request: Request,
    context_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    result = await get_context_cues(db, context_id=context_id)
    return ApiResponse(data=NavigationCuesOut.model_validate(result))
