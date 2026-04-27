"""Favorite routes & recurring trip detection."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.services.favorite_route_service import (
    create_favorite_route,
    delete_favorite_route,
    detect_recurring_trips,
    list_favorite_routes,
    list_recurring_trips,
    promote_recurring_to_favorite,
    use_favorite_route,
)

router = APIRouter(prefix="/routes", tags=["favorite-routes"])


class CreateFavoriteRouteRequest(BaseModel):
    name: str = Field(max_length=200)
    origin_lat: float = Field(ge=-90, le=90)
    origin_lng: float = Field(ge=-180, le=180)
    dest_lat: float = Field(ge=-90, le=90)
    dest_lng: float = Field(ge=-180, le=180)
    mode: str = "voiture"
    origin_label: str | None = None
    dest_label: str | None = None


class PromoteRecurringRequest(BaseModel):
    recurring_trip_id: str
    name: str = Field(max_length=200)


@router.post("/favorites", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def create_favorite(
    request: Request,
    body: CreateFavoriteRouteRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await create_favorite_route(
        db,
        user_id=user.id,
        name=body.name,
        origin_lat=body.origin_lat,
        origin_lng=body.origin_lng,
        dest_lat=body.dest_lat,
        dest_lng=body.dest_lng,
        mode=body.mode,
        origin_label=body.origin_label,
        dest_label=body.dest_label,
    )
    await db.commit()
    return ApiResponse(data=result)


@router.get("/favorites", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def list_favorites(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(
        data=await list_favorite_routes(db, user_id=user.id, limit=limit)
    )


@router.post("/favorites/{route_id}/use", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def use_favorite(
    request: Request,
    route_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await use_favorite_route(db, user_id=user.id, route_id=route_id)
    await db.commit()
    return ApiResponse(data=result)


@router.delete("/favorites/{route_id}", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def delete_favorite(
    request: Request,
    route_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await delete_favorite_route(db, user_id=user.id, route_id=route_id)
    await db.commit()
    return ApiResponse(data=result)


@router.post("/recurring/detect", response_model=ApiResponse[dict])
@limiter.limit("10/minute")
async def detect_recurring(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await detect_recurring_trips(db, user_id=user.id)
    await db.commit()
    return ApiResponse(data=result)


@router.get("/recurring", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def list_recurring(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(
        data=await list_recurring_trips(db, user_id=user.id, limit=limit)
    )


@router.post("/recurring/promote", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def promote_recurring(
    request: Request,
    body: PromoteRecurringRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await promote_recurring_to_favorite(
        db,
        user_id=user.id,
        recurring_trip_id=uuid.UUID(body.recurring_trip_id),
        name=body.name,
    )
    await db.commit()
    return ApiResponse(data=result)
