from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.user import User
from app.services.ai_navigation_voice_service import (
    generate_trip_vocal_summary,
    get_realtime_voice_config,
    process_voice_navigation_command,
)

router = APIRouter(prefix="/ai/navigation", tags=["ai-navigation"])


class VoiceCommandRequest(BaseModel):
    audio_url: str
    lang: str = "fon"
    session_id: str | None = None


class TripSummaryRequest(BaseModel):
    session_id: uuid.UUID
    lang: str = "fr"


@router.post("/voice-command", response_model=ApiResponse[dict])
@limiter.limit("20/minute")
async def voice_navigation_command(
    request: Request,
    body: VoiceCommandRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    result = await process_voice_navigation_command(
        audio_url=body.audio_url,
        lang=body.lang,
        session_id=body.session_id,
        db=db,
    )
    return ApiResponse(data=result)


@router.get("/realtime-config", response_model=ApiResponse[dict])
@limiter.limit("10/minute")
async def realtime_voice_config(
    request: Request,
    user: User = Depends(get_current_user),
):
    _ = (request, user)
    result = await get_realtime_voice_config()
    return ApiResponse(data=result)


@router.post("/trip-summary", response_model=ApiResponse[dict])
@limiter.limit("10/minute")
async def trip_vocal_summary(
    request: Request,
    body: TripSummaryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    try:
        result = await generate_trip_vocal_summary(
            session_id=body.session_id,
            lang=body.lang,
            db=db,
        )
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid session_id") from exc
    return ApiResponse(data=result)
