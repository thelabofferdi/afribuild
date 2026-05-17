from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.contribution import Contribution, ContributionStatus
from app.services.route_risk_service import weather_flood_penalty
from app.services.routing_provider import _build_fallback_steps
from app.services.spatial_math import min_distance_to_geometry_m

RISK_CATEGORY_WEIGHTS = {
    "incident": 0.38,
    "accident": 0.35,
    "flood": 0.34,
    "road_damage": 0.26,
    "safety": 0.22,
    "transport": 0.12,
    "infrastructure": 0.1,
}


async def _load_recent_signals(
    db: AsyncSession,
    origin: dict[str, float],
    destination: dict[str, float],
) -> list[dict[str, Any]]:
    origin_lat = float(origin["lat"])
    origin_lng = float(origin["lng"])
    destination_lat = float(destination["lat"])
    destination_lng = float(destination["lng"])

    min_lat = min(origin_lat, destination_lat) - settings.ROUTING_BBOX_MARGIN_DEGREES
    max_lat = max(origin_lat, destination_lat) + settings.ROUTING_BBOX_MARGIN_DEGREES
    min_lng = min(origin_lng, destination_lng) - settings.ROUTING_BBOX_MARGIN_DEGREES
    max_lng = max(origin_lng, destination_lng) + settings.ROUTING_BBOX_MARGIN_DEGREES

    cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.ROUTING_INCIDENT_LOOKBACK_HOURS)

    stmt = (
        select(Contribution)
        .where(
            Contribution.status == ContributionStatus.published,
            Contribution.published_at.is_not(None),
            Contribution.published_at >= cutoff,
            Contribution.lat.is_not(None),
            Contribution.lng.is_not(None),
            Contribution.lat.between(min_lat, max_lat),
            Contribution.lng.between(min_lng, max_lng),
        )
        .limit(250)
    )

    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "lat": float(row.lat),
            "lng": float(row.lng),
            "category": (row.category or "").strip().lower(),
        }
        for row in rows
        if row.lat is not None and row.lng is not None
    ]


def score_routes(
    routes: list[dict[str, Any]],
    signals: list[dict[str, Any]],
    avoid_categories: set[str],
    prefer_fastest: bool,
    weather_context: dict | None = None,
) -> list[dict[str, Any]]:
    if not routes:
        return []

    min_duration = min(max(float(route["duration_s"]), 1.0) for route in routes)
    scored: list[dict[str, Any]] = []

    for route in routes:
        geometry = route["geometry"]
        risk_score = 0.0
        reasons: list[str] = []

        for signal in signals:
            distance_to_route = min_distance_to_geometry_m(
                geometry,
                float(signal["lat"]),
                float(signal["lng"]),
            )
            if distance_to_route > 750:
                continue

            category = str(signal.get("category") or "other")
            base_weight = RISK_CATEGORY_WEIGHTS.get(category, 0.09)
            if category in avoid_categories:
                base_weight *= 1.5

            proximity = max(0.0, 1.0 - (distance_to_route / 750.0))
            contribution = base_weight * proximity
            risk_score += contribution

            if contribution >= 0.06:
                reasons.append(f"recent {category} reports nearby")

        if weather_context:
            rain_penalty = weather_flood_penalty(float(weather_context.get("rain_mm_1h", 0.0)))
            if rain_penalty > 0.0:
                risk_score += rain_penalty
                reasons.append("pluie récente, risque inondation")

        unique_reasons = list(dict.fromkeys(reasons))
        if route["provider"] == "fallback":
            unique_reasons.append("provider fallback in use")

        bounded_risk = min(risk_score, 1.0)
        travel_component = min_duration / max(float(route["duration_s"]), 1.0)
        if not prefer_fastest:
            travel_component = min(1.0, travel_component + 0.08)

        score = max(0.05, min(0.99, (0.65 * travel_component) + (0.35 * (1.0 - bounded_risk))))
        confidence = 0.94 - (0.45 * bounded_risk)
        if route["provider"] == "fallback":
            confidence -= 0.12
        confidence = max(0.2, min(0.99, confidence))

        scored.append(
            {
                "provider": route["provider"],
                "geometry": route["geometry"],
                "distance_m": round(float(route["distance_m"]), 2),
                "duration_s": round(float(route["duration_s"]), 2),
                "score": round(score, 3),
                "confidence_score": round(confidence, 3),
                "penalty_reasons": unique_reasons[:3],
                "provider_steps": route.get("provider_steps") or _build_fallback_steps(route["geometry"], str(route.get("mode") or "voiture")),
                "maneuver_source": str(route.get("maneuver_source") or ("provider" if route.get("provider_steps") else "fallback")),
            }
        )

    scored.sort(key=lambda item: (-item["score"], item["duration_s"]))
    for idx, item in enumerate(scored, start=1):
        item["rank"] = idx
    return scored
