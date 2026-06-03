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


def _map_maneuver(maneuver_type: str, modifier: str | None) -> str:
    maneuver_type = (maneuver_type or "continue").strip().lower()
    modifier = (modifier or "").strip().lower()

    if maneuver_type == "depart":
        return "depart"
    if maneuver_type == "arrive":
        return "arrive"
    if maneuver_type in {"roundabout", "rotary"}:
        return "roundabout_exit"
    if maneuver_type in {"turn", "end of road", "fork", "merge", "on ramp", "off ramp"}:
        if modifier in {"left", "sharp left"}:
            return "turn_left"
        if modifier in {"right", "sharp right"}:
            return "turn_right"
        if modifier == "slight left":
            return "slight_left"
        if modifier == "slight right":
            return "slight_right"
        if modifier == "uturn":
            return "u_turn"
    if maneuver_type in {"new name", "notification", "continue"}:
        return "continue"
    return maneuver_type.replace(" ", "_")


def _instruction_text(*, maneuver_type: str, street_name: str | None, exit_number: int | None) -> str:
    if maneuver_type == "arrive":
        return "Vous etes arrive a destination"
    if maneuver_type == "depart":
        return "Demarrez et suivez l'itineraire"
    if maneuver_type == "turn_left":
        text = "Tournez a gauche"
    elif maneuver_type == "turn_right":
        text = "Tournez a droite"
    elif maneuver_type == "slight_left":
        text = "Prenez legerement a gauche"
    elif maneuver_type == "slight_right":
        text = "Prenez legerement a droite"
    elif maneuver_type == "keep_left":
        text = "Restez a gauche"
    elif maneuver_type == "keep_right":
        text = "Restez a droite"
    elif maneuver_type == "u_turn":
        text = "Faites demi-tour"
    elif maneuver_type == "roundabout_exit":
        text = f"Au rond-point, prenez la sortie {exit_number}" if exit_number else "Au rond-point, prenez la sortie indiquee"
    else:
        text = "Continuez tout droit"

    if street_name and maneuver_type not in {"arrive", "depart"}:
        text = f"{text} sur {street_name}"
    return text


def _trigger_distance_m(mode: str, maneuver_type: str) -> float:
    if maneuver_type == "arrive":
        return 30.0
    if mode == "pieton":
        return 80.0
    return 280.0


def _build_guidance_steps(route: dict[str, Any], steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mode = str(route.get("mode") or "voiture")
    guidance_steps: list[dict[str, Any]] = []
    for index, step in enumerate(steps):
        maneuver = step.get("maneuver") or {}
        maneuver_type = _map_maneuver(str(maneuver.get("type") or "continue"), maneuver.get("modifier"))
        street_name = str(step.get("street_name") or "").strip() or None
        exit_number = int(maneuver.get("exit")) if maneuver.get("exit") is not None else None
        location = maneuver.get("location") or []
        if isinstance(location, list) and len(location) >= 2:
            maneuver_point = {"lat": float(location[1]), "lng": float(location[0])}
        else:
            maneuver_point = None
        text = _instruction_text(maneuver_type=maneuver_type, street_name=street_name, exit_number=exit_number)
        guidance_steps.append(
            {
                "index": index,
                "step_index": int(step.get("step_index") or index),
                "maneuver_type": maneuver_type,
                "distance_m": round(float(step.get("distance_m") or 0.0), 3),
                "duration_s": round(float(step.get("duration_s") or 0.0), 3),
                "street_name": street_name,
                "geometry_index_start": max(0, int(step.get("geometry_index_start") or 0)),
                "geometry_index_end": max(0, int(step.get("geometry_index_end") or 0)),
                "trigger_distance_m": _trigger_distance_m(mode, maneuver_type),
                "instruction_text": text,
                "speech_text": text,
                "maneuver_point": maneuver_point,
            }
        )
    return guidance_steps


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

        provider_steps = route.get("provider_steps") or _build_fallback_steps(
            route["geometry"],
            str(route.get("mode") or "voiture"),
        )

        scored.append(
            {
                "provider": route["provider"],
                "geometry": route["geometry"],
                "distance_m": round(float(route["distance_m"]), 2),
                "duration_s": round(float(route["duration_s"]), 2),
                "score": round(score, 3),
                "confidence_score": round(confidence, 3),
                "penalty_reasons": unique_reasons[:3],
                "guidance_steps": _build_guidance_steps(route, provider_steps),
                "provider_steps": provider_steps,
                "maneuver_source": str(route.get("maneuver_source") or ("provider" if route.get("provider_steps") else "fallback")),
            }
        )

    scored.sort(key=lambda item: (-item["score"], item["duration_s"]))
    for idx, item in enumerate(scored, start=1):
        item["rank"] = idx
    return scored
