from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_optional_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.schemas.navigation import NavigationStartRequest, NavigationPositionRequest
from app.schemas.routing import RoutingComputeRequest
from app.services.navigation_service import (
    arrive_navigation_session,
    build_turn_by_turn_instructions,
    compute_shareable_eta,
    get_navigation_guidance,
    get_navigation_instructions,
    get_navigation_session,
    get_shared_navigation_eta,
    list_navigation_sessions,
    recompute_navigation,
    start_navigation_session,
    update_navigation_position,
)

router = APIRouter(prefix="/navigation", tags=["navigation"])


@router.post("/sessions", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def nav_start(
    request: Request,
    body: NavigationStartRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await start_navigation_session(
        db,
        user_id=user.id,
        origin=body.origin.model_dump(),
        destination=body.destination.model_dump(),
        mode=body.mode,
        route_options=body.route_options,
        trip_id=body.trip_id,
    )
    return ApiResponse(data=payload)


@router.get("/sessions", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def nav_list(
    request: Request,
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    items = await list_navigation_sessions(db, user_id=user.id, limit=limit)
    return ApiResponse(data={"items": items, "meta": {"count": len(items)}})


@router.get("/sessions/{session_id}", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def nav_get(
    request: Request,
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await get_navigation_session(db, user_id=user.id, session_id=session_id))


@router.post("/sessions/{session_id}/position", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def nav_position(
    request: Request,
    session_id: uuid.UUID,
    body: NavigationPositionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(
        data=await update_navigation_position(
            db,
            user_id=user.id,
            session_id=session_id,
            lat=body.lat,
            lng=body.lng,
            speed_kph=body.speed_kph,
            heading_deg=body.heading_deg,
        )
    )


@router.post("/sessions/{session_id}/reroute", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def nav_reroute(
    request: Request,
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await recompute_navigation(db, user_id=user.id, session_id=session_id))


@router.post("/sessions/{session_id}/arrive", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def nav_arrive(
    request: Request,
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await arrive_navigation_session(db, user_id=user.id, session_id=session_id))


@router.get("/sessions/{session_id}/instructions", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def nav_instructions(
    request: Request,
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await get_navigation_instructions(db, user_id=user.id, session_id=session_id)
    return ApiResponse(data={**payload, "meta": {"count": len(payload.get("items") or [])}})


@router.get("/sessions/{session_id}/guidance", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def nav_guidance(
    request: Request,
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await get_navigation_guidance(db, user_id=user.id, session_id=session_id)
    return ApiResponse(data=payload)


@router.post("/sessions/{session_id}/share", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def nav_share(
    request: Request,
    session_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await compute_shareable_eta(db, user_id=user.id, session_id=session_id))


@router.post("/instructions", response_model=ApiResponse[dict])
@limiter.limit("40/minute")
async def nav_public_instructions(
    request: Request,
    body: RoutingComputeRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Stateless turn-by-turn instructions — no account required."""
    _ = (request, user)
    from app.services.routing_service import compute_routing
    route_result = await compute_routing(db, body.model_dump())
    alternatives = route_result.get("alternatives") or []
    if not alternatives:
        return ApiResponse(data={"instructions": [], "meta": {"count": 0}})

    best = alternatives[0]
    geometry = best.get("geometry") or []
    instructions = build_turn_by_turn_instructions(geometry, body.mode)
    return ApiResponse(
        data={
            "instructions": instructions,
            "route": {
                "distance_m": best.get("distance_m", 0),
                "duration_s": best.get("duration_s", 0),
                "geometry": geometry,
            },
            "meta": {"count": len(instructions), "mode": body.mode},
        }
    )


@router.get("/share/{share_token}", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def nav_shared_eta(
    request: Request,
    share_token: str,
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await get_shared_navigation_eta(db, share_token=share_token))
