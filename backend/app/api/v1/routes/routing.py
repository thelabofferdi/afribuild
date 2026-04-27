from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_optional_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.schemas.routing import RoutingComputeOut, RoutingComputeRequest
from app.schemas.routing_preview import (
    RoutingCorridorPlacesOut,
    RoutingCorridorPlacesRequest,
    RoutingPreviewOut,
    RoutingPreviewRequest,
)
from app.services.routing_service import compute_routing
from app.services.routing_preview_service import build_routing_corridor_places, build_routing_preview

router = APIRouter(prefix="/routing", tags=["routing"])


@router.post("/compute", response_model=ApiResponse[RoutingComputeOut])
@limiter.limit("40/minute")
async def compute_route(
    request: Request,
    body: RoutingComputeRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await compute_routing(db, body.model_dump())
    return ApiResponse(data=RoutingComputeOut.model_validate(result))


@router.post("/preview", response_model=ApiResponse[RoutingPreviewOut])
@limiter.limit("40/minute")
async def compute_route_preview(
    request: Request,
    body: RoutingPreviewRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    result = await build_routing_preview(db, body.model_dump())
    return ApiResponse(data=result)


@router.post("/corridor-places", response_model=ApiResponse[RoutingCorridorPlacesOut])
@limiter.limit("40/minute")
async def routing_corridor_places(
    request: Request,
    body: RoutingCorridorPlacesRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    result = await build_routing_corridor_places(
        db,
        geometry=body.geometry,
        radius_m=body.radius_m,
        categories=body.categories,
        limit=body.limit,
    )
    return ApiResponse(data=result)
