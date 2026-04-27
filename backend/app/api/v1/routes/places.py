from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_optional_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.user import User
from app.services.places_service import (
    accept_place_contribution_mission,
    complete_place_contribution_mission,
    get_reference_image_proxy_content,
    get_place_reference_images,
    get_place_details,
    list_nearby_places,
    record_search_history,
    reverse_geocode,
    search_places,
)

router = APIRouter(prefix="/places", tags=["places"])


@router.get("/search", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def places_search(
    request: Request,
    q: str = Query(..., min_length=1, max_length=255),
    lat: float | None = Query(None),
    lng: float | None = Query(None),
    bbox: str | None = Query(None, description="min_lng,min_lat,max_lng,max_lat"),
    limit: int = Query(20, ge=1, le=50),
    types: list[str] = Query(default_factory=list),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    bbox_tuple = None
    if bbox:
        try:
            parts = [float(part.strip()) for part in bbox.split(",")]
        except ValueError as exc:
            raise AppError(ErrorCode.VALIDATION_ERROR, "bbox contains invalid coordinates") from exc
        if len(parts) != 4:
            raise AppError(ErrorCode.VALIDATION_ERROR, "bbox must be 'min_lng,min_lat,max_lng,max_lat'")
        min_lng, min_lat, max_lng, max_lat = parts
        if min_lng > max_lng or min_lat > max_lat:
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")
        bbox_tuple = (min_lng, min_lat, max_lng, max_lat)
    payload = await search_places(db, query=q, lat=lat, lng=lng, bbox=bbox_tuple, limit=limit, types=types)
    if user is not None:
        await record_search_history(db, user_id=user.id, query=q, place_type=types[0] if types else None, result_count=payload["meta"]["count"])
    return ApiResponse(data=payload)


@router.get("/reverse", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def places_reverse(
    request: Request,
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    limit: int = Query(5, ge=1, le=10),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await reverse_geocode(db, lat=lat, lng=lng, limit=limit))


@router.get("/nearby", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def places_nearby(
    request: Request,
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    radius_m: int = Query(1500, ge=100, le=10000),
    categories: list[str] = Query(default_factory=list),
    limit: int = Query(20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await list_nearby_places(db, lat=lat, lng=lng, radius_m=radius_m, categories=categories, limit=limit))


@router.get("/{place_id}", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def places_details(
    request: Request,
    place_id: str,
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await get_place_details(db, place_id=place_id))


@router.get("/{place_id}/reference-images", response_model=ApiResponse[dict])
@limiter.limit("40/minute")
async def places_reference_images(
    request: Request,
    place_id: str,
    limit: int = Query(8, ge=1, le=20),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await get_place_reference_images(
        db,
        place_id=place_id,
        user_id=user.id if user is not None else None,
        limit=limit,
        proxy_base_url=str(request.base_url).rstrip("/"),
    )
    return ApiResponse(data=payload)


@router.get("/reference-images/proxy")
@limiter.limit("120/minute")
async def places_reference_images_proxy(
    request: Request,
    u: str = Query(..., min_length=1),
    sig: str = Query(..., min_length=1),
):
    _ = request
    payload = await get_reference_image_proxy_content(token=u, sig=sig)
    return Response(
        content=payload["content"],
        media_type=str(payload["content_type"]),
        headers={"Cache-Control": str(payload["cache_control"])},
    )


@router.post("/{place_id}/contribution-mission/accept", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def places_accept_contribution_mission(
    request: Request,
    place_id: str,
    body: dict,
    user: User = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    if user is None:
        raise AppError(ErrorCode.UNAUTHORIZED, "Authentication required")
    payload = await accept_place_contribution_mission(
        db,
        user_id=user.id,
        place_id=place_id,
        required_images=body.get("required_images"),
    )
    return ApiResponse(data=payload)


@router.post("/{place_id}/contribution-mission/complete", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def places_complete_contribution_mission(
    request: Request,
    place_id: str,
    body: dict,
    user: User = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    if user is None:
        raise AppError(ErrorCode.UNAUTHORIZED, "Authentication required")
    media_refs = body.get("media_refs") if isinstance(body.get("media_refs"), list) else []
    payload = await complete_place_contribution_mission(
        db,
        user_id=user.id,
        place_id=place_id,
        media_refs=media_refs,
        note=body.get("note"),
        category_hint=body.get("category_hint"),
    )
    return ApiResponse(data=payload)
