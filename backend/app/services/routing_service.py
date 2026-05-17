from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.routing_cache import (
    get_cached_response as _get_cached_response,
    normalize_request_payload,
    routing_cache_key,
    set_cached_response as _set_cached_response,
)
from app.services.routing_provider import (
    RoutingProviderError,
    build_fallback_routes as _build_fallback_routes,
    _build_fallback_steps,
    extract_provider_steps as _extract_provider_steps,
    fetch_provider_routes as _fetch_provider_routes,
)
from app.services.routing_scoring import (
    _load_recent_signals,
    score_routes,
)

__all__ = [
    "RoutingProviderError",
    "compute_routing",
    "normalize_request_payload",
    "score_routes",
    "_build_fallback_steps",
    "_extract_provider_steps",
    "_fetch_provider_routes",
    "_get_cached_response",
    "_load_recent_signals",
    "_set_cached_response",
]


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

    try:
        provider_routes = await _fetch_provider_routes(origin, destination, mode, alternatives)
    except (RoutingProviderError, httpx.HTTPError):
        provider_routes = _build_fallback_routes(origin, destination, mode, alternatives)

    if len(provider_routes) < alternatives:
        fallback_topup = _build_fallback_routes(origin, destination, mode, alternatives)
        provider_routes.extend(fallback_topup[: alternatives - len(provider_routes)])

    signals = await _load_recent_signals(db, origin, destination)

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

    weather_info: dict | None = None
    try:
        from app.services.weather_service import (  # noqa: PLC0415
            compute_weather_penalty,
            fetch_current_weather,
        )

        origin_weather = await fetch_current_weather(float(origin["lat"]), float(origin["lng"]), db=db)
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
