from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return earth_radius * (2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)))


def normalize_geometry(geometry: list[list[float]] | list[tuple[float, float]] | None) -> list[list[float]]:
    output: list[list[float]] = []
    for coord in geometry or []:
        if not isinstance(coord, (list, tuple)) or len(coord) < 2:
            continue
        lng = round(float(coord[0]), 6)
        lat = round(float(coord[1]), 6)
        output.append([lng, lat])
    return output


def closest_geometry_index(geometry: list[list[float]], lat: float, lng: float) -> int:
    if not geometry:
        return 0
    best_idx = 0
    best_dist = float("inf")
    for idx, (point_lng, point_lat) in enumerate(geometry):
        dist = haversine_m(lat, lng, float(point_lat), float(point_lng))
        if dist < best_dist:
            best_dist = dist
            best_idx = idx
    return best_idx


def cumulative_distances(geometry: list[list[float]]) -> list[float]:
    if not geometry:
        return []
    cumulative = [0.0]
    total = 0.0
    for start, end in zip(geometry, geometry[1:]):
        total += haversine_m(float(start[1]), float(start[0]), float(end[1]), float(end[0]))
        cumulative.append(total)
    return cumulative


def distance_along_route_m(geometry: list[list[float]], cumulative: list[float], lat: float, lng: float) -> float:
    if not geometry or not cumulative:
        return 0.0
    idx = closest_geometry_index(geometry, lat, lng)
    return float(cumulative[min(idx, len(cumulative) - 1)])


def min_distance_to_geometry_m(geometry: list[list[float]], lat: float, lng: float) -> float:
    if not geometry:
        return float("inf")
    return min(haversine_m(lat, lng, float(point_lat), float(point_lng)) for point_lng, point_lat in geometry)


def line_wkt(geometry: list[list[float]]) -> str:
    points = ", ".join(f"{float(lng)} {float(lat)}" for lng, lat in geometry)
    return f"LINESTRING({points})"


def route_hash(
    *,
    geometry: list[list[float]],
    mode: str,
    corridor_radius_m: int,
    version: str,
) -> str:
    normalized = {
        "geometry": normalize_geometry(geometry),
        "mode": str(mode).strip().lower(),
        "corridor_radius_m": int(corridor_radius_m),
        "version": str(version),
    }
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_side(*, prev_lat: float | None, prev_lng: float | None, lat: float, lng: float, poi_lat: float, poi_lng: float) -> str:
    if prev_lat is None or prev_lng is None:
        return "unknown"

    heading = bearing_deg(prev_lat, prev_lng, lat, lng)
    bearing_to_poi = bearing_deg(lat, lng, poi_lat, poi_lng)
    delta = (bearing_to_poi - heading + 360.0) % 360.0
    if delta < 45.0 or delta > 315.0:
        return "ahead"
    if delta < 180.0:
        return "right"
    return "left"


def bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_lambda = math.radians(lng2 - lng1)
    x = math.sin(delta_lambda) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(delta_lambda)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def derive_feature_category(*, layer: str | None, tags: dict[str, Any]) -> str:
    amenity = str(tags.get("amenity") or "").strip().lower()
    shop = str(tags.get("shop") or "").strip().lower()
    tourism = str(tags.get("tourism") or "").strip().lower()

    if amenity in {"pharmacy"}:
        return "pharmacy"
    if amenity in {"hospital", "clinic"}:
        return "hospital"
    if amenity in {"bank", "atm"}:
        return "bank"
    if amenity in {"fuel"}:
        return "fuel"
    if amenity in {"school", "college", "university"}:
        return "school"
    if amenity in {"bus_station", "taxi", "ferry_terminal"}:
        return "transport"
    if amenity in {"marketplace"}:
        return "market"

    if shop in {"mall", "department_store"}:
        return "mall"
    if shop in {"supermarket", "convenience", "market"}:
        return "market"

    if tourism in {"hotel", "guest_house", "hostel"}:
        return "hotel"

    normalized_layer = str(layer or "").strip().lower()
    return normalized_layer or "poi"
