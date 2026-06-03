from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_optional_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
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


class RouteWeatherPoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class RouteWeatherRequest(BaseModel):
    origin_lat: float | None = Field(default=None, ge=-90, le=90)
    origin_lng: float | None = Field(default=None, ge=-180, le=180)
    destination_lat: float | None = Field(default=None, ge=-90, le=90)
    destination_lng: float | None = Field(default=None, ge=-180, le=180)
    points: list[RouteWeatherPoint] = Field(default_factory=list)


@router.post("/route", response_model=ApiResponse[dict])
@limiter.limit("40/minute")
async def route_weather(
    request: Request,
    body: RouteWeatherRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    if len(body.points) >= 2:
        origin = body.points[0]
        destination = body.points[-1]
        origin_lat = origin.lat
        origin_lng = origin.lng
        destination_lat = destination.lat
        destination_lng = destination.lng
    elif None not in (body.origin_lat, body.origin_lng, body.destination_lat, body.destination_lng):
        origin_lat = float(body.origin_lat)  # type: ignore[arg-type]
        origin_lng = float(body.origin_lng)  # type: ignore[arg-type]
        destination_lat = float(body.destination_lat)  # type: ignore[arg-type]
        destination_lng = float(body.destination_lng)  # type: ignore[arg-type]
    else:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "Provide either points with at least two items or origin/destination coordinates",
        )

    info = await get_route_weather_info(
        db,
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        destination_lat=destination_lat,
        destination_lng=destination_lng,
    )
    return ApiResponse(data=info)
