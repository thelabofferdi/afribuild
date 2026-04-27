"""
Service de risque et passabilité des routes.

- Météo temps réel (OpenWeatherMap) avec cache Redis
- Passabilité d'un segment à partir des vitesses observées + incidents + météo
- Pénalité inondation pondérée
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.traffic import IncidentEvent, SegmentSpeedObservation

logger = logging.getLogger(__name__)

_REDIS_CLIENT = None


def _get_redis():
    global _REDIS_CLIENT  # noqa: PLW0603
    if _REDIS_CLIENT is None:
        from redis.asyncio import from_url  # noqa: PLC0415
        _REDIS_CLIENT = from_url(settings.REDIS_URL, decode_responses=True)
    return _REDIS_CLIENT


async def fetch_weather_for_bbox(
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
) -> dict[str, Any]:
    """
    Retourne les données météo actuelles pour le centre de la bbox.
    Cache Redis TTL = WEATHER_CACHE_TTL_SECONDS. Fallback gracieux si clé absente ou erreur.
    """
    center_lat = (min_lat + max_lat) / 2
    center_lng = (min_lng + max_lng) / 2
    cache_key = f"weather:{round(center_lat, 2)}:{round(center_lng, 2)}"

    # Vérifier le cache
    try:
        redis = _get_redis()
        cached = await redis.get(cache_key)
        if cached:
            data = json.loads(cached)
            data["source"] = "cache"
            return data
    except Exception:
        logger.debug("Redis weather cache miss or error", exc_info=True)

    # Fallback si pas de clé API
    if not settings.OPENWEATHERMAP_API_KEY:
        return {"rain_mm_1h": 0.0, "condition": "unknown", "source": "unavailable"}

    try:
        async with httpx.AsyncClient(timeout=settings.OPENWEATHERMAP_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={"lat": center_lat, "lon": center_lng, "appid": settings.OPENWEATHERMAP_API_KEY},
            )
            resp.raise_for_status()
            body = resp.json()

        rain_mm = float(body.get("rain", {}).get("1h", 0.0))
        condition = body.get("weather", [{}])[0].get("main", "unknown") if body.get("weather") else "unknown"
        result = {"rain_mm_1h": rain_mm, "condition": condition, "source": "openweathermap"}

        # Mettre en cache
        try:
            redis = _get_redis()
            await redis.setex(cache_key, settings.WEATHER_CACHE_TTL_SECONDS, json.dumps(result))
        except Exception:
            logger.debug("Failed to cache weather result", exc_info=True)

        return result

    except Exception:
        logger.warning("Weather fetch failed for (%.2f, %.2f)", center_lat, center_lng, exc_info=True)
        return {"rain_mm_1h": 0.0, "condition": "unknown", "source": "unavailable"}


def weather_flood_penalty(rain_mm_1h: float) -> float:
    """Pénalité de passabilité en fonction de la pluie récente."""
    if rain_mm_1h > 10.0:
        return 0.5
    if rain_mm_1h > 3.0:
        return 0.25
    return 0.0


async def compute_segment_passability(
    db: AsyncSession,
    segment_key: str,
    lookback_hours: int = 24,
) -> dict[str, Any]:
    """
    Calcule un score de passabilité [0, 1] pour un segment de route.

    Sources : vitesses GPS observées + incidents récents + météo actuelle.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)

    # Vitesses observées sur ce segment
    speed_stmt = (
        select(func.avg(SegmentSpeedObservation.avg_speed_kph).label("avg_speed"))
        .where(
            SegmentSpeedObservation.segment_key == segment_key,
            SegmentSpeedObservation.bucket_start >= cutoff,
        )
    )
    speed_row = (await db.execute(speed_stmt)).one_or_none()
    avg_speed_kph: float | None = float(speed_row.avg_speed) if speed_row and speed_row.avg_speed else None

    # Décoder les coordonnées depuis le segment_key (format "seg:{lat}:{lng}")
    incident_count = 0
    parts = segment_key.split(":")
    if len(parts) >= 3:
        try:
            seg_lat = float(parts[1])
            seg_lng = float(parts[2])
            coord_tolerance = 0.001  # ~100m
            incident_stmt = (
                select(func.count(IncidentEvent.id))
                .where(
                    IncidentEvent.event_at >= cutoff,
                    IncidentEvent.lat.is_not(None),
                    IncidentEvent.lng.is_not(None),
                    IncidentEvent.lat.between(seg_lat - coord_tolerance, seg_lat + coord_tolerance),
                    IncidentEvent.lng.between(seg_lng - coord_tolerance, seg_lng + coord_tolerance),
                )
            )
            incident_count = int((await db.execute(incident_stmt)).scalar() or 0)
            weather = await fetch_weather_for_bbox(
                min_lat=seg_lat - 0.01,
                max_lat=seg_lat + 0.01,
                min_lng=seg_lng - 0.01,
                max_lng=seg_lng + 0.01,
            )
        except (ValueError, IndexError):
            weather = {"rain_mm_1h": 0.0, "condition": "unknown", "source": "unavailable"}
    else:
        weather = {"rain_mm_1h": 0.0, "condition": "unknown", "source": "unavailable"}

    # Calcul du score
    if avg_speed_kph is None and incident_count == 0:
        base = 0.5  # inconnu
        data_quality = "low"
    else:
        base = max(0.0, 1.0 - 0.15 * incident_count)
        if avg_speed_kph is not None and avg_speed_kph < 5.0:
            base *= 0.5
        data_quality = "high"

    penalty = weather_flood_penalty(float(weather.get("rain_mm_1h", 0.0)))
    passability = max(0.0, min(1.0, base - penalty))

    return {
        "segment_key": segment_key,
        "passability": round(passability, 3),
        "avg_speed_kph": round(avg_speed_kph, 1) if avg_speed_kph is not None else None,
        "incident_count": incident_count,
        "weather_penalty": round(penalty, 3),
        "weather_condition": weather.get("condition", "unknown"),
        "data_quality": data_quality,
    }
