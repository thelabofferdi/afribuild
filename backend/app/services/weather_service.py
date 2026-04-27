from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.weather import WeatherRouteCache

WEATHER_PENALTY_FACTORS: dict[str, float] = {
    "Thunderstorm": 0.45,
    "Drizzle": 0.10,
    "Rain": 0.25,
    "Snow": 0.30,
    "Mist": 0.08,
    "Fog": 0.15,
    "Haze": 0.05,
    "Dust": 0.10,
    "Tornado": 0.80,
    "Squall": 0.40,
}

FLOOD_RISK_RAIN_THRESHOLD_MM = 10.0
POOR_VISIBILITY_THRESHOLD_M = 1000.0


def _weather_cache_key(lat: float, lng: float) -> str:
    rounded = f"{round(lat, 2)}:{round(lng, 2)}"
    return hashlib.sha256(rounded.encode()).hexdigest()[:32]


async def fetch_current_weather(
    lat: float, lng: float, *, use_cache: bool = True, db: AsyncSession | None = None
) -> dict[str, Any]:
    if not settings.OPENWEATHERMAP_API_KEY:
        return _fallback_weather(lat, lng)

    if use_cache and db is not None:
        cached = await _get_cached_weather(db, lat, lng)
        if cached is not None:
            return cached

    try:
        async with httpx.AsyncClient(
            timeout=settings.OPENWEATHERMAP_TIMEOUT_SECONDS
        ) as client:
            response = await client.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={
                    "lat": lat,
                    "lon": lng,
                    "appid": settings.OPENWEATHERMAP_API_KEY,
                    "units": "metric",
                    "lang": "fr",
                },
            )
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, httpx.TimeoutException):
        return _fallback_weather(lat, lng)

    weather_main = data.get("weather", [{}])[0].get("main", "Clear")
    weather_desc = data.get("weather", [{}])[0].get("description", "")
    temp = data.get("main", {}).get("temp")
    humidity = data.get("main", {}).get("humidity")
    wind_speed = data.get("wind", {}).get("speed")
    rain_1h = data.get("rain", {}).get("1h", 0.0)
    visibility = data.get("visibility")

    result = {
        "weather_main": weather_main,
        "weather_description": weather_desc,
        "temp_celsius": temp,
        "humidity_percent": humidity,
        "wind_speed_ms": wind_speed,
        "rain_1h_mm": rain_1h,
        "visibility_m": visibility,
        "lat": lat,
        "lng": lng,
        "source": "openweathermap",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }

    if db is not None:
        await _cache_weather(db, lat, lng, result)

    return result


def _fallback_weather(lat: float, lng: float) -> dict[str, Any]:
    return {
        "weather_main": "Clear",
        "weather_description": "donnees meteo indisponibles",
        "temp_celsius": None,
        "humidity_percent": None,
        "wind_speed_ms": None,
        "rain_1h_mm": 0.0,
        "visibility_m": None,
        "lat": lat,
        "lng": lng,
        "source": "fallback",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def compute_weather_penalty(weather: dict[str, Any]) -> dict[str, Any]:
    weather_main = weather.get("weather_main", "Clear")
    rain_mm = float(weather.get("rain_1h_mm") or 0.0)
    visibility = weather.get("visibility_m")

    base_penalty = WEATHER_PENALTY_FACTORS.get(weather_main, 0.0)

    flood_risk = rain_mm >= FLOOD_RISK_RAIN_THRESHOLD_MM
    if flood_risk:
        base_penalty = max(base_penalty, 0.35)

    poor_visibility = visibility is not None and visibility < POOR_VISIBILITY_THRESHOLD_M
    if poor_visibility:
        base_penalty += 0.05

    penalty_factor = min(1.0, base_penalty)

    alerts: list[str] = []
    if flood_risk:
        alerts.append(f"Risque d'inondation : {rain_mm:.1f}mm de pluie en 1h")
    if poor_visibility:
        alerts.append(f"Visibilite reduite : {visibility:.0f}m")
    if weather_main == "Thunderstorm":
        alerts.append("Orage en cours — prudence sur la route")
    if weather_main == "Tornado":
        alerts.append("ALERTE TORNADE — evitez les deplacements")

    comfort_score = max(0.0, 1.0 - penalty_factor)

    return {
        "penalty_factor": round(penalty_factor, 3),
        "comfort_score": round(comfort_score, 3),
        "flood_risk": flood_risk,
        "poor_visibility": poor_visibility,
        "alerts": alerts,
        "weather_main": weather_main,
    }


def apply_weather_to_route_score(
    base_score: float,
    penalty: dict[str, Any],
) -> float:
    penalty_factor = penalty.get("penalty_factor", 0.0)
    return round(base_score * (1.0 - penalty_factor * 0.5), 4)


async def get_route_weather_info(
    db: AsyncSession,
    *,
    origin_lat: float,
    origin_lng: float,
    destination_lat: float,
    destination_lng: float,
) -> dict[str, Any]:
    origin_weather = await fetch_current_weather(origin_lat, origin_lng, db=db)
    dest_weather = await fetch_current_weather(destination_lat, destination_lng, db=db)

    origin_penalty = compute_weather_penalty(origin_weather)
    dest_penalty = compute_weather_penalty(dest_weather)

    worst_penalty = max(
        origin_penalty["penalty_factor"],
        dest_penalty["penalty_factor"],
    )

    all_alerts = list({*origin_penalty["alerts"], *dest_penalty["alerts"]})

    return {
        "origin": {
            "weather": origin_weather,
            "penalty": origin_penalty,
        },
        "destination": {
            "weather": dest_weather,
            "penalty": dest_penalty,
        },
        "route_summary": {
            "worst_penalty_factor": round(worst_penalty, 3),
            "comfort_score": round(max(0.0, 1.0 - worst_penalty), 3),
            "alerts": all_alerts,
            "recommendation": _route_recommendation(worst_penalty, all_alerts),
        },
    }


def _route_recommendation(penalty: float, alerts: list[str]) -> str:
    if penalty >= 0.5:
        return "Conditions dangereuses — reportez votre trajet si possible"
    if penalty >= 0.3:
        return "Conditions difficiles — roulez prudemment et reduisez votre vitesse"
    if penalty >= 0.1:
        return "Conditions legerement degradees — restez vigilant"
    return "Conditions favorables pour votre trajet"


async def _get_cached_weather(
    db: AsyncSession, lat: float, lng: float
) -> dict[str, Any] | None:
    cache_key = _weather_cache_key(lat, lng)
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


async def _cache_weather(
    db: AsyncSession, lat: float, lng: float, weather: dict[str, Any]
) -> None:
    cache_key = _weather_cache_key(lat, lng)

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
