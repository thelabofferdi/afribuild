from __future__ import annotations

import hashlib
import json
import math
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from redis.asyncio import from_url
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.contribution import Contribution, ContributionStatus

MODE_TO_PROFILE = {
    "moto": "driving",
    "voiture": "driving",
    "pieton": "walking",
}

MODE_SPEED_M_S = {
    "moto": 11.0,
    "voiture": 13.5,
    "pieton": 1.3,
}

RISK_CATEGORY_WEIGHTS = {
    "incident": 0.38,
    "accident": 0.35,
    "flood": 0.34,
    "road_damage": 0.26,
    "safety": 0.22,
    "transport": 0.12,
    "infrastructure": 0.1,
}


class RoutingProviderError(Exception):
    pass


def normalize_request_payload(payload: dict[str, Any]) -> str:
    options = payload.get("options") or {}
    origin = payload.get("origin") or {}
    destination = payload.get("destination") or {}

    avoid_categories = sorted(
        {
            str(category).strip().lower()
            for category in options.get("avoid_categories", [])
            if str(category).strip()
        }
    )

    canonical = {
        "origin": {
            "lat": round(float(origin["lat"]), 5),
            "lng": round(float(origin["lng"]), 5),
        },
        "destination": {
            "lat": round(float(destination["lat"]), 5),
            "lng": round(float(destination["lng"]), 5),
        },
        "mode": str(payload.get("mode", "voiture")).lower(),
        "alternatives": int(options.get("alternatives", 3)),
        "avoid_categories": avoid_categories,
        "prefer_fastest": bool(options.get("prefer_fastest", True)),
    }
    return json.dumps(canonical, separators=(",", ":"), sort_keys=True)


def routing_cache_key(normalized_payload: str) -> str:
    digest = hashlib.sha256(normalized_payload.encode("utf-8")).hexdigest()
    return f"routing:compute:{digest}"


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return earth_radius * c


def _geometry_distance_m(geometry: list[list[float]]) -> float:
    total = 0.0
    for i in range(len(geometry) - 1):
        lng1, lat1 = geometry[i]
        lng2, lat2 = geometry[i + 1]
        total += _haversine_m(lat1, lng1, lat2, lng2)
    return total


def _closest_geometry_index(
    geometry: list[list[float]],
    *,
    lng: float,
    lat: float,
    start_index: int = 0,
) -> int:
    if not geometry:
        return 0
    start = max(0, min(int(start_index), len(geometry) - 1))
    best_index = start
    best_distance = float("inf")
    for index in range(start, len(geometry)):
        point_lng, point_lat = geometry[index]
        distance = _haversine_m(lat, lng, float(point_lat), float(point_lng))
        if distance < best_distance:
            best_distance = distance
            best_index = index
    return best_index


def _build_fallback_steps(geometry: list[list[float]], mode: str) -> list[dict[str, Any]]:
    if len(geometry) < 2:
        return []
    speed = MODE_SPEED_M_S.get(mode, MODE_SPEED_M_S["voiture"])
    steps: list[dict[str, Any]] = []
    for index, (start, end) in enumerate(zip(geometry, geometry[1:])):
        distance = _haversine_m(float(start[1]), float(start[0]), float(end[1]), float(end[0]))
        duration = distance / speed if speed > 0 else distance
        maneuver_type = "continue"
        if index == 0:
            maneuver_type = "depart"
        if index == len(geometry) - 2:
            maneuver_type = "arrive"
        steps.append(
            {
                "leg_index": 0,
                "step_index": index,
                "distance_m": float(distance),
                "duration_s": float(duration),
                "maneuver": {
                    "type": maneuver_type,
                    "modifier": None,
                    "location": [float(end[0]), float(end[1])],
                    "exit": None,
                },
                "street_name": None,
                "destination_hint": None,
                "geometry_index_start": index,
                "geometry_index_end": index + 1,
            }
        )
    return steps


def _extract_provider_steps(route: dict[str, Any], geometry: list[list[float]]) -> list[dict[str, Any]]:
    legs = route.get("legs") or []
    if not isinstance(legs, list):
        return []

    output: list[dict[str, Any]] = []
    geometry_cursor = 0

    for leg_index, leg in enumerate(legs):
        steps = leg.get("steps") or []
        if not isinstance(steps, list):
            continue
        for step_index, step in enumerate(steps):
            maneuver = step.get("maneuver") or {}
            location = maneuver.get("location") or []
            if isinstance(location, list) and len(location) >= 2:
                man_lng = float(location[0])
                man_lat = float(location[1])
            else:
                fallback_point = (
                    geometry[min(max(geometry_cursor, 0), max(0, len(geometry) - 1))]
                    if geometry
                    else [0.0, 0.0]
                )
                man_lng, man_lat = float(fallback_point[0]), float(fallback_point[1])

            step_geometry = ((step.get("geometry") or {}).get("coordinates")) or []
            if isinstance(step_geometry, list) and step_geometry:
                start_coord = step_geometry[0]
                end_coord = step_geometry[-1]
                start_idx = _closest_geometry_index(
                    geometry,
                    lng=float(start_coord[0]),
                    lat=float(start_coord[1]),
                    start_index=geometry_cursor,
                )
                end_idx = _closest_geometry_index(
                    geometry,
                    lng=float(end_coord[0]),
                    lat=float(end_coord[1]),
                    start_index=start_idx,
                )
            else:
                start_idx = _closest_geometry_index(
                    geometry,
                    lng=man_lng,
                    lat=man_lat,
                    start_index=geometry_cursor,
                )
                end_idx = min(len(geometry) - 1, start_idx + 1) if geometry else start_idx

            geometry_cursor = max(geometry_cursor, end_idx)
            output.append(
                {
                    "leg_index": int(leg_index),
                    "step_index": int(step_index),
                    "distance_m": float(step.get("distance") or 0.0),
                    "duration_s": float(step.get("duration") or 0.0),
                    "maneuver": {
                        "type": str(maneuver.get("type") or "continue"),
                        "modifier": str(maneuver.get("modifier")) if maneuver.get("modifier") is not None else None,
                        "location": [man_lng, man_lat],
                        "exit": int(maneuver.get("exit")) if maneuver.get("exit") is not None else None,
                    },
                    "street_name": str(step.get("name") or "") or None,
                    "destination_hint": str(step.get("destinations") or "") or None,
                    "geometry_index_start": int(start_idx),
                    "geometry_index_end": int(max(start_idx, end_idx)),
                }
            )

    return output


def _min_distance_to_geometry_m(geometry: list[list[float]], lat: float, lng: float) -> float:
    if not geometry:
        return float("inf")
    distances = [_haversine_m(lat, lng, point_lat, point_lng) for point_lng, point_lat in geometry]
    return min(distances)


def _fallback_geometry(origin: dict[str, float], destination: dict[str, float], variant: int) -> list[list[float]]:
    origin_lat = float(origin["lat"])
    origin_lng = float(origin["lng"])
    destination_lat = float(destination["lat"])
    destination_lng = float(destination["lng"])

    if variant == 0:
        return [[origin_lng, origin_lat], [destination_lng, destination_lat]]

    mid_lat = (origin_lat + destination_lat) / 2
    mid_lng = (origin_lng + destination_lng) / 2
    dx = destination_lng - origin_lng
    dy = destination_lat - origin_lat
    norm = math.hypot(dx, dy) or 1.0

    magnitude = 0.008 if variant == 1 else 0.014
    sign = 1 if variant == 1 else -1
    offset_lng = sign * (-dy / norm) * magnitude
    offset_lat = sign * (dx / norm) * magnitude

    detour_lng = max(-180.0, min(180.0, mid_lng + offset_lng))
    detour_lat = max(-90.0, min(90.0, mid_lat + offset_lat))
    return [[origin_lng, origin_lat], [detour_lng, detour_lat], [destination_lng, destination_lat]]


def _build_fallback_routes(
    origin: dict[str, float],
    destination: dict[str, float],
    mode: str,
    alternatives: int,
) -> list[dict[str, Any]]:
    speed = MODE_SPEED_M_S.get(mode, MODE_SPEED_M_S["voiture"])
    routes: list[dict[str, Any]] = []
    for variant in range(max(1, alternatives)):
        geometry = _fallback_geometry(origin, destination, variant)
        distance_m = _geometry_distance_m(geometry)
        duration_s = distance_m / speed if speed > 0 else distance_m
        fallback_steps = _build_fallback_steps(geometry, mode)
        routes.append(
            {
                "provider": "fallback",
                "mode": mode,
                "geometry": geometry,
                "distance_m": distance_m,
                "duration_s": duration_s,
                "provider_steps": fallback_steps,
                "maneuver_source": "fallback",
            }
        )
    return routes


async def _fetch_provider_routes(
    origin: dict[str, float],
    destination: dict[str, float],
    mode: str,
    alternatives: int,
) -> list[dict[str, Any]]:
    profile = MODE_TO_PROFILE.get(mode, "driving")
    origin_coord = f"{origin['lng']},{origin['lat']}"
    destination_coord = f"{destination['lng']},{destination['lat']}"
    url = f"{settings.ROUTING_PROVIDER_URL.rstrip('/')}/route/v1/{profile}/{origin_coord};{destination_coord}"

    params = {
        "alternatives": "true" if alternatives > 1 else "false",
        "overview": "full",
        "geometries": "geojson",
        "steps": "true" if getattr(settings, "NAV_GUIDANCE_PROVIDER_STEPS_ENABLED", True) else "false",
    }

    timeout = httpx.Timeout(settings.ROUTING_PROVIDER_TIMEOUT_SECONDS)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url, params=params)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise RoutingProviderError("routing provider request failed") from exc

    payload = response.json()
    raw_routes = payload.get("routes")
    if not isinstance(raw_routes, list) or not raw_routes:
        raise RoutingProviderError("routing provider response missing routes")

    routes: list[dict[str, Any]] = []
    for route in raw_routes[: max(1, alternatives)]:
        geometry = ((route.get("geometry") or {}).get("coordinates")) or []
        if not geometry:
            continue
        provider_steps = _extract_provider_steps(route, geometry)
        routes.append(
            {
                "provider": "osrm",
                "mode": mode,
                "geometry": geometry,
                "distance_m": float(route.get("distance") or _geometry_distance_m(geometry)),
                "duration_s": float(route.get("duration") or 0.0),
                "provider_steps": provider_steps,
                "maneuver_source": "provider" if provider_steps else "fallback",
            }
        )

    if not routes:
        raise RoutingProviderError("routing provider returned empty geometries")
    return routes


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
            distance_to_route = _min_distance_to_geometry_m(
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

        # Pénalité météo (inondation)
        if weather_context:
            from app.services.route_risk_service import weather_flood_penalty  # noqa: PLC0415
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


async def _get_cached_response(cache_key: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        cached = await client.get(cache_key)
    except RedisError:
        return None
    finally:
        with suppress(Exception):
            await client.aclose()

    if not cached:
        return None

    try:
        parsed = json.loads(cached)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    parsed["cached"] = True
    return parsed


async def _set_cached_response(cache_key: str, payload: dict[str, Any]) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(
            cache_key,
            json.dumps(payload, separators=(",", ":"), sort_keys=True),
            ex=settings.ROUTING_CACHE_TTL_SECONDS,
        )
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()


async def compute_routing(db: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    normalized_payload = normalize_request_payload(payload)
    cache_key = routing_cache_key(normalized_payload)

    cached = await _get_cached_response(cache_key)
    if cached is not None:
        return cached

    origin = payload["origin"]
    destination = payload["destination"]
    mode = str(payload.get("mode", "voiture"))
    options = payload.get("options") or {}
    alternatives = int(options.get("alternatives", 3))
    alternatives = max(1, min(3, alternatives))

    provider_routes: list[dict[str, Any]]
    try:
        provider_routes = await _fetch_provider_routes(origin, destination, mode, alternatives)
    except (RoutingProviderError, httpx.HTTPError):
        provider_routes = _build_fallback_routes(origin, destination, mode, alternatives)

    if len(provider_routes) < alternatives:
        fallback_topup = _build_fallback_routes(origin, destination, mode, alternatives)
        provider_routes.extend(fallback_topup[: alternatives - len(provider_routes)])

    signals = await _load_recent_signals(db, origin, destination)

    # Météo temps réel pour scorer les risques d'inondation
    weather_context: dict | None = None
    try:
        from app.services.route_risk_service import fetch_weather_for_bbox  # noqa: PLC0415
        min_lat = min(float(origin["lat"]), float(destination["lat"])) - settings.ROUTING_BBOX_MARGIN_DEGREES
        max_lat = max(float(origin["lat"]), float(destination["lat"])) + settings.ROUTING_BBOX_MARGIN_DEGREES
        min_lng = min(float(origin["lng"]), float(destination["lng"])) - settings.ROUTING_BBOX_MARGIN_DEGREES
        max_lng = max(float(origin["lng"]), float(destination["lng"])) + settings.ROUTING_BBOX_MARGIN_DEGREES
        weather_context = await fetch_weather_for_bbox(min_lat, max_lat, min_lng, max_lng)
    except Exception:
        pass

    # Enhanced weather info from weather_service
    weather_info: dict | None = None
    try:
        from app.services.weather_service import (  # noqa: PLC0415
            compute_weather_penalty,
            fetch_current_weather,
        )
        origin_weather = await fetch_current_weather(
            float(origin["lat"]), float(origin["lng"]), db=db
        )
        weather_penalty = compute_weather_penalty(origin_weather)
        weather_info = {
            "weather": origin_weather,
            "driving_impact": weather_penalty,
        }
    except Exception:
        pass

    scored = score_routes(
        provider_routes,
        signals,
        avoid_categories={
            str(category).strip().lower()
            for category in options.get("avoid_categories", [])
            if str(category).strip()
        },
        prefer_fastest=bool(options.get("prefer_fastest", True)),
        weather_context=weather_context,
    )

    result: dict[str, Any] = {
        "alternatives": scored[:alternatives],
        "cached": False,
    }
    if weather_info:
        result["weather"] = weather_info

    await _set_cached_response(cache_key, result)
    return result
