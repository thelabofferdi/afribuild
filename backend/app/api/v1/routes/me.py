from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.user import User
from app.services.trip_service import (
    build_trip_sessions_v1,
    get_user_trip,
    get_user_trip_points,
    list_user_map_traces,
    list_user_trips,
    materialize_public_mobility_tiles_v2,
    map_match_telemetry_v1,
    trip_to_dict,
)
from app.services.places_service import (
    clear_search_history,
    delete_saved_place,
    list_saved_places,
    list_search_history,
    mark_saved_place_homework,
    patch_saved_place,
    upsert_saved_place,
)
from app.services.privacy_service import purge_user_private_data

router = APIRouter(prefix="/me", tags=["me"])


def _parse_iso_datetime(value: str | None, *, field_name: str) -> datetime | None:
    if value is None:
        return None
    try:
        ts = datetime.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, f"Invalid {field_name}") from exc
    return ts


async def _refresh_user_trip_index(db: AsyncSession, *, user_id: uuid.UUID) -> None:
    await map_match_telemetry_v1(db, limit=3000)
    await build_trip_sessions_v1(
        db,
        lookback_hours=168,
        gap_minutes=20,
        min_points=2,
        user_id=user_id,
    )
    await materialize_public_mobility_tiles_v2(
        db,
        lookback_hours=168,
        window_minutes=15,
        user_id=user_id,
    )


@router.get("/trips", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def me_list_trips(
    request: Request,
    cursor: str | None = Query(None),
    since: str | None = Query(None),
    until: str | None = Query(None),
    mode: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    await _refresh_user_trip_index(db, user_id=user.id)
    payload = await list_user_trips(
        db,
        user_id=user.id,
        cursor=cursor,
        limit=limit,
        since=_parse_iso_datetime(since, field_name="since"),
        until=_parse_iso_datetime(until, field_name="until"),
        mode=mode,
    )
    return ApiResponse(data={"items": payload["items"], "meta": {"next_cursor": payload["next_cursor"]}})


@router.get("/trips/{trip_id}", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def me_get_trip(
    trip_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    await _refresh_user_trip_index(db, user_id=user.id)
    trip = await get_user_trip(db, user_id=user.id, trip_id=trip_id)
    return ApiResponse(data=trip_to_dict(trip))


@router.get("/trips/{trip_id}/points", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def me_get_trip_points(
    trip_id: uuid.UUID,
    request: Request,
    limit: int = Query(5000, ge=1, le=5000),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    await _refresh_user_trip_index(db, user_id=user.id)
    points = await get_user_trip_points(db, user_id=user.id, trip_id=trip_id, limit=limit)
    return ApiResponse(data={"items": points, "meta": {"count": len(points)}})


@router.get("/map/traces", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def me_map_traces(
    request: Request,
    since: str | None = Query(None),
    until: str | None = Query(None),
    min_lat: float | None = Query(None),
    max_lat: float | None = Query(None),
    min_lng: float | None = Query(None),
    max_lng: float | None = Query(None),
    limit: int = Query(3000, ge=1, le=5000),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request

    if (min_lat is None) != (max_lat is None):
        raise AppError(ErrorCode.VALIDATION_ERROR, "min_lat and max_lat must be provided together")
    if (min_lng is None) != (max_lng is None):
        raise AppError(ErrorCode.VALIDATION_ERROR, "min_lng and max_lng must be provided together")
    if min_lat is not None and max_lat is not None and min_lat > max_lat:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid latitude bounds")
    if min_lng is not None and max_lng is not None and min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid longitude bounds")

    await _refresh_user_trip_index(db, user_id=user.id)
    data = await list_user_map_traces(
        db,
        user_id=user.id,
        since=_parse_iso_datetime(since, field_name="since"),
        until=_parse_iso_datetime(until, field_name="until"),
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        limit=limit,
    )
    return ApiResponse(data=data)


@router.get("/search-history", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def me_list_search_history(
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    items = await list_search_history(db, user_id=user.id, limit=limit)
    return ApiResponse(data={"items": items, "meta": {"count": len(items)}})


@router.delete("/search-history", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def me_clear_search_history(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    deleted = await clear_search_history(db, user_id=user.id)
    return ApiResponse(data={"deleted_count": deleted})


@router.get("/places", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def me_list_places(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    items = await list_saved_places(db, user_id=user.id)
    return ApiResponse(data={"items": items, "meta": {"count": len(items)}})


@router.post("/places", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def me_create_place(
    request: Request,
    body: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    place = body.get("place") or body
    label = str(body.get("label") or place.get("label") or place.get("name") or "Saved place")
    payload = await upsert_saved_place(db, user_id=user.id, label=label, place=place)
    return ApiResponse(data=payload)


@router.patch("/places/{place_id}", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def me_update_place(
    request: Request,
    place_id: uuid.UUID,
    body: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await patch_saved_place(
        db,
        user_id=user.id,
        saved_place_id=place_id,
        label=body.get("label"),
        is_home=body.get("is_home"),
        is_work=body.get("is_work"),
    )
    return ApiResponse(data=payload)


@router.delete("/places/{place_id}", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def me_delete_place(
    request: Request,
    place_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    deleted = await delete_saved_place(db, user_id=user.id, saved_place_id=place_id)
    return ApiResponse(data={"deleted_count": deleted})


@router.post("/places/{place_id}/mark-home", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def me_mark_home(
    request: Request,
    place_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await mark_saved_place_homework(db, user_id=user.id, saved_place_id=place_id, mark="home")
    return ApiResponse(data=payload)


@router.post("/places/{place_id}/mark-work", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def me_mark_work(
    request: Request,
    place_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    payload = await mark_saved_place_homework(db, user_id=user.id, saved_place_id=place_id, mark="work")
    return ApiResponse(data=payload)


@router.delete("/privacy/data", response_model=ApiResponse[dict])
@limiter.limit("5/minute")
async def me_delete_private_data(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    deleted = await purge_user_private_data(db, user_id=user.id)
    return ApiResponse(data={"deleted": deleted})
