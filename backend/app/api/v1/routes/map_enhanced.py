"""Enhanced map endpoints: clustering, zone intelligence, annotations, heatmap."""
import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_optional_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.user import User
from app.services.annotation_service import (
    agree_annotation,
    create_annotation,
    get_annotations_in_viewport,
)
from app.services.clustering_service import cluster_contributions
from app.services.contribution_heatmap_service import (
    compute_contribution_heatmap,
    get_category_summary,
)
from app.services.zone_intelligence_service import get_zone_stats

router = APIRouter(prefix="/map", tags=["map-enhanced"])


# ── Smart Clustering ──────────────────────────────────────────────────

@router.get("/clusters", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def map_clusters(
    request: Request,
    min_lat: float = Query(..., ge=-90, le=90),
    max_lat: float = Query(..., ge=-90, le=90),
    min_lng: float = Query(..., ge=-180, le=180),
    max_lng: float = Query(..., ge=-180, le=180),
    zoom: int = Query(12, ge=1, le=18),
    category: str | None = Query(None),
    since_hours: int | None = Query(None, ge=1, le=720),
    limit: int = Query(500, ge=1, le=2000),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    result = await cluster_contributions(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        zoom=zoom,
        category=category,
        since_hours=since_hours,
        limit=limit,
    )
    return ApiResponse(data=result)


# ── Zone Intelligence ─────────────────────────────────────────────────

@router.get("/zone-stats", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def zone_stats(
    request: Request,
    min_lat: float = Query(..., ge=-90, le=90),
    max_lat: float = Query(..., ge=-90, le=90),
    min_lng: float = Query(..., ge=-180, le=180),
    max_lng: float = Query(..., ge=-180, le=180),
    since_hours: int = Query(168, ge=1, le=720),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    result = await get_zone_stats(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        since_hours=since_hours,
    )
    return ApiResponse(data=result)


# ── Collaborative Annotations ────────────────────────────────────────

class CreateAnnotationRequest(BaseModel):
    annotation_type: str
    lat: float
    lng: float
    rating: int
    comment: str | None = None
    tags: str | None = None


class AgreeAnnotationRequest(BaseModel):
    agrees: bool


@router.post("/annotations", status_code=201, response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def create_map_annotation(
    request: Request,
    body: CreateAnnotationRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await create_annotation(
        db,
        author_id=user.id,
        annotation_type=body.annotation_type,
        lat=body.lat,
        lng=body.lng,
        rating=body.rating,
        comment=body.comment,
        tags=body.tags,
    )
    await db.commit()
    return ApiResponse(data=result)


@router.get("/annotations", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def list_annotations(
    request: Request,
    min_lat: float = Query(..., ge=-90, le=90),
    max_lat: float = Query(..., ge=-90, le=90),
    min_lng: float = Query(..., ge=-180, le=180),
    max_lng: float = Query(..., ge=-180, le=180),
    annotation_type: str | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    result = await get_annotations_in_viewport(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        annotation_type=annotation_type,
        limit=limit,
    )
    return ApiResponse(data=result)


@router.post("/annotations/{annotation_id}/agree", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def agree_on_annotation(
    annotation_id: uuid.UUID,
    request: Request,
    body: AgreeAnnotationRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await agree_annotation(
        db,
        annotation_id=annotation_id,
        user_id=user.id,
        agrees=body.agrees,
    )
    await db.commit()
    return ApiResponse(data=result)


# ── Contribution Heatmap ──────────────────────────────────────────────

@router.get("/heatmap/contributions", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def contribution_heatmap(
    request: Request,
    min_lat: float = Query(..., ge=-90, le=90),
    max_lat: float = Query(..., ge=-90, le=90),
    min_lng: float = Query(..., ge=-180, le=180),
    max_lng: float = Query(..., ge=-180, le=180),
    category: str | None = Query(None),
    since_hours: int = Query(168, ge=1, le=720),
    limit: int = Query(2000, ge=1, le=5000),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    result = await compute_contribution_heatmap(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        category=category,
        since_hours=since_hours,
        limit=limit,
    )
    return ApiResponse(data=result)


@router.get("/heatmap/categories", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def category_summary(
    request: Request,
    min_lat: float = Query(..., ge=-90, le=90),
    max_lat: float = Query(..., ge=-90, le=90),
    min_lng: float = Query(..., ge=-180, le=180),
    max_lng: float = Query(..., ge=-180, le=180),
    since_hours: int = Query(168, ge=1, le=720),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    result = await get_category_summary(
        db,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        since_hours=since_hours,
    )
    return ApiResponse(data=result)
