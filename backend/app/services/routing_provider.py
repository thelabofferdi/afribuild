from __future__ import annotations

import math
from typing import Any

import httpx

from app.core.config import settings
from app.services.spatial_math import haversine_m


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


class RoutingProviderError(Exception):
    pass


def _geometry_distance_m(geometry: list[list[float]]) -> float:
    total = 0.0
    for i in range(len(geometry) - 1):
        lng1, lat1 = geometry[i]
        lng2, lat2 = geometry[i + 1]
        total += haversine_m(lat1, lng1, lat2, lng2)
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
        distance = haversine_m(lat, lng, float(point_lat), float(point_lng))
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
        distance = haversine_m(float(start[1]), float(start[0]), float(end[1]), float(end[0]))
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


def extract_provider_steps(route: dict[str, Any], geometry: list[list[float]]) -> list[dict[str, Any]]:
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


def build_fallback_geometry(origin: dict[str, float], destination: dict[str, float], variant: int) -> list[list[float]]:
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


def build_fallback_routes(
    origin: dict[str, float],
    destination: dict[str, float],
    mode: str,
    alternatives: int,
) -> list[dict[str, Any]]:
    speed = MODE_SPEED_M_S.get(mode, MODE_SPEED_M_S["voiture"])
    routes: list[dict[str, Any]] = []
    for variant in range(max(1, alternatives)):
        geometry = build_fallback_geometry(origin, destination, variant)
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


async def fetch_provider_routes(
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
        provider_steps = extract_provider_steps(route, geometry)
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
