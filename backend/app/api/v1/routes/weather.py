from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_optional_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.services.weather_service import (
    compute_weather_penalty,
    fetch_current_weather,
    get_route_weather_info,
)

router = APIRouter(prefix="/weather", tags=["weather"])


@router.get("/current", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def current_weather(
    request: Request,
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    weather = await fetch_current_weather(lat, lng, db=db)
    penalty = compute_weather_penalty(weather)
    return ApiResponse(data={"weather": weather, "driving_impact": penalty})


class RouteWeatherRequest(BaseModel):
    origin_lat: float
    origin_lng: float
    destination_lat: float
    destination_lng: float


@router.post("/route", response_model=ApiResponse[dict])
@limiter.limit("40/minute")
async def route_weather(
    request: Request,
    body: RouteWeatherRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    info = await get_route_weather_info(
        db,
        origin_lat=body.origin_lat,
        origin_lng=body.origin_lng,
        destination_lat=body.destination_lat,
        destination_lng=body.destination_lng,
    )
    return ApiResponse(data=info)
