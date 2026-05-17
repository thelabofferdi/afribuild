from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.weather import WeatherRouteCache


def weather_cache_key(lat: float, lng: float) -> str:
    rounded = f"{round(lat, 2)}:{round(lng, 2)}"
    return hashlib.sha256(rounded.encode()).hexdigest()[:32]


async def get_cached_weather(db: AsyncSession, lat: float, lng: float) -> dict[str, Any] | None:
    cache_key = weather_cache_key(lat, lng)
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.WEATHER_CACHE_TTL_SECONDS)

    stmt = select(WeatherRouteCache).where(
        WeatherRouteCache.cache_key == cache_key,
        WeatherRouteCache.fetched_at >= cutoff,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        return None

    return {
        "weather_main": row.weather_main,
        "weather_description": row.weather_description,
        "temp_celsius": row.temp_celsius,
        "humidity_percent": row.humidity_percent,
        "wind_speed_ms": row.wind_speed_ms,
        "rain_1h_mm": row.rain_1h_mm,
        "visibility_m": row.visibility_m,
        "lat": lat,
        "lng": lng,
        "source": "cache",
        "fetched_at": row.fetched_at.isoformat() if row.fetched_at else None,
    }


async def cache_weather(db: AsyncSession, lat: float, lng: float, weather: dict[str, Any]) -> None:
    cache_key = weather_cache_key(lat, lng)

    existing = (
        await db.execute(
            select(WeatherRouteCache).where(WeatherRouteCache.cache_key == cache_key)
        )
    ).scalar_one_or_none()

    if existing:
        existing.weather_main = weather["weather_main"]
        existing.weather_description = weather.get("weather_description", "")
        existing.temp_celsius = weather.get("temp_celsius")
        existing.humidity_percent = weather.get("humidity_percent")
        existing.wind_speed_ms = weather.get("wind_speed_ms")
        existing.rain_1h_mm = weather.get("rain_1h_mm", 0.0)
        existing.visibility_m = weather.get("visibility_m")
        existing.fetched_at = datetime.now(timezone.utc)
    else:
        row = WeatherRouteCache(
            id=uuid.uuid4(),
            cache_key=cache_key,
            lat=lat,
            lng=lng,
            weather_main=weather["weather_main"],
            weather_description=weather.get("weather_description", ""),
            temp_celsius=weather.get("temp_celsius"),
            humidity_percent=weather.get("humidity_percent"),
            wind_speed_ms=weather.get("wind_speed_ms"),
            rain_1h_mm=weather.get("rain_1h_mm", 0.0),
            visibility_m=weather.get("visibility_m"),
            fetched_at=datetime.now(timezone.utc),
        )
        db.add(row)

    await db.flush()
