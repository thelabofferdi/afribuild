from __future__ import annotations

import hashlib
import json
import math
from contextlib import suppress
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.observability import (
    incr_routing_corridor_places_request,
    incr_routing_landmark_preview_hits,
    incr_routing_preview_cache_event,
    incr_routing_preview_request,
    observe_routing_preview_alternative_count,
)
from app.core.responses import ErrorCode
from app.models.osm import OsmFeature
from app.schemas.routing_preview import (
    RoutingCorridorPlacesOut,
    RoutingPreviewAlternative,
    RoutingPreviewLandmark,
    RoutingPreviewMeta,
    RoutingPreviewOut,
    RoutingPreviewPoi,
    RoutingPreviewSummary,
    RoutingRiskSummary,
)
from app.services.routing_service import compute_routing


DEFAULT_CORRIDOR_CATEGORIES = {
    "poi",
    "pharmacy",
    "hospital",
    "bank",
    "market",
    "mall",
    "fuel",
    "school",
    "transport",
    "hotel",
}


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return earth_radius * (2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)))


def _min_distance_to_geometry_m(geometry: list[list[float]], lat: float, lng: float) -> float:
    if not geometry:
        return float("inf")
    return min(_haversine_m(lat, lng, float(point_lat), float(point_lng)) for point_lng, point_lat in geometry)


def _cumulative_distances(geometry: list[list[float]]) -> list[float]:
    if not geometry:
        return []
    cumulative = [0.0]
    total = 0.0
    for start, end in zip(geometry, geometry[1:]):
        total += _haversine_m(float(start[1]), float(start[0]), float(end[1]), float(end[0]))
        cumulative.append(total)
    return cumulative


def _distance_along_route_m(geometry: list[list[float]], cumulative: list[float], lat: float, lng: float) -> float:
    if not geometry or not cumulative:
        return 0.0
    best_index = 0
    best_distance = float("inf")
    for idx, (point_lng, point_lat) in enumerate(geometry):
        dist = _haversine_m(lat, lng, float(point_lat), float(point_lng))
        if dist < best_distance:
            best_distance = dist
            best_index = idx
    return float(cumulative[min(best_index, len(cumulative) - 1)])


def _format_duration_label(duration_s: float) -> str:
    total_minutes = max(1, int(round(duration_s / 60.0)))
    if total_minutes < 60:
        return f"{total_minutes} min"
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if minutes == 0:
        return f"{hours} h"
    return f"{hours} h {minutes} min"


def _format_distance_label(distance_m: float) -> str:
    if distance_m < 1000:
        return f"{int(round(distance_m))} m"
    km = distance_m / 1000.0
    return f"{km:.1f}".replace(".", ",") + " km"


def _duration_delta_label(delta_sec: float) -> str:
    if abs(delta_sec) < 1:
        return "0 min"
    minutes = int(round(abs(delta_sec) / 60.0))
    minutes = max(1, minutes)
    sign = "+" if delta_sec > 0 else "-"
    return f"{sign}{minutes} min"


def _distance_delta_label(delta_m: float) -> str:
    if abs(delta_m) < 1:
        return "0 m"
    sign = "+" if delta_m > 0 else "-"
    if abs(delta_m) < 1000:
        return f"{sign}{int(round(abs(delta_m)))} m"
    return f"{sign}{abs(delta_m) / 1000.0:.1f}".replace(".", ",") + " km"


def _derive_category(*, layer: str | None, tags: dict[str, Any]) -> str:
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
    if normalized_layer:
        return normalized_layer
    return "poi"


def _reference_images_available(tags: dict[str, Any]) -> bool:
    return any(
        str(tags.get(key) or "").strip()
        for key in ["image", "wikipedia", "wikidata", "wikimedia_commons"]
    )


def _risk_summary_from_alternative(alternative: dict[str, Any]) -> RoutingRiskSummary:
    reasons = [str(item).strip() for item in (alternative.get("penalty_reasons") or []) if str(item).strip()]
    incident_count = 0
    for item in reasons:
        low = item.lower()
        if "incident" in low or "reports nearby" in low:
            incident_count += 1

    if incident_count >= 3:
        level = "high"
    elif incident_count >= 1:
        level = "medium"
    else:
        level = "low"

    return RoutingRiskSummary(level=level, notes=reasons[:3], incident_count_proxy=incident_count)


def _corridor_cache_key(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"routing:corridor_places:{digest}"


def _preview_cache_key(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"routing:preview:{digest}"


async def _cache_get(cache_key: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key)
    except RedisError:
        return None
    finally:
        with suppress(Exception):
            await client.aclose()
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


async def _cache_set(cache_key: str, payload: dict[str, Any], ttl: int) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(cache_key, json.dumps(payload, separators=(",", ":"), sort_keys=True), ex=max(30, int(ttl)))
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()


def _line_wkt(geometry: list[list[float]]) -> str:
    points = ", ".join(f"{float(lng)} {float(lat)}" for lng, lat in geometry)
    return f"LINESTRING({points})"


async def _fetch_corridor_places(
    db: AsyncSession,
    *,
    geometry: list[list[float]],
    radius_m: int,
    categories: set[str],
    limit: int,
) -> list[RoutingPreviewPoi]:
    if len(geometry) < 2:
        return []

    wkt = _line_wkt(geometry)
    query_limit = max(limit * 25, 150)
    stmt = (
        select(
            OsmFeature,
            func.ST_Y(func.ST_PointOnSurface(OsmFeature.geom)).label("lat"),
            func.ST_X(func.ST_PointOnSurface(OsmFeature.geom)).label("lng"),
        )
        .where(
            OsmFeature.layer != "road",
            func.ST_DWithin(
                func.ST_Transform(OsmFeature.geom, 3857),
                func.ST_Transform(func.ST_GeomFromText(wkt, 4326), 3857),
                int(radius_m),
            )
        )
        .limit(query_limit)
    )
    rows = (await db.execute(stmt)).all()

    cumulative = _cumulative_distances(geometry)
    dedup: dict[int, RoutingPreviewPoi] = {}
    for feature, row_lat, row_lng in rows:
        lat = float(row_lat) if row_lat is not None else None
        lng = float(row_lng) if row_lng is not None else None
        if lat is None or lng is None:
            continue

        tags = feature.tags if isinstance(feature.tags, dict) else {}
        category = _derive_category(layer=feature.layer, tags=tags)
        if categories and category not in categories:
            continue

        distance_to_route = _min_distance_to_geometry_m(geometry, lat, lng)
        if distance_to_route > float(radius_m) * 1.3:
            continue

        existing = dedup.get(int(feature.osm_id))
        if existing is not None and existing.distance_to_route_m <= distance_to_route:
            continue

        poi = RoutingPreviewPoi(
            place_id=f"osm:{feature.osm_id}",
            name=str(feature.name or tags.get("name") or tags.get("brand") or f"POI {feature.osm_id}"),
            category=category,
            lat=lat,
            lng=lng,
            distance_to_route_m=round(distance_to_route, 3),
            distance_along_route_m=round(_distance_along_route_m(geometry, cumulative, lat, lng), 3),
            reference_images_available=_reference_images_available(tags),
        )
        dedup[int(feature.osm_id)] = poi

    items = sorted(
        dedup.values(),
        key=lambda poi: (float(poi.distance_to_route_m), float(poi.distance_along_route_m), str(poi.place_id)),
    )
    return items[: max(1, int(limit))]


def _landmarks_from_pois(pois: list[RoutingPreviewPoi], *, limit: int, radius_m: int) -> list[RoutingPreviewLandmark]:
    output: list[RoutingPreviewLandmark] = []
    for poi in pois[: max(0, int(limit))]:
        score = max(0.0, 1.0 - (float(poi.distance_to_route_m) / max(1.0, float(radius_m))))
        output.append(
            RoutingPreviewLandmark(
                place_id=poi.place_id,
                name=poi.name,
                category=poi.category,
                distance_to_route_m=poi.distance_to_route_m,
                confidence=round(min(1.0, max(0.0, score)), 4),
            )
        )
    return output


def _pedestrian_candidate_alternatives(alternatives: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not alternatives:
        return []
    selected = alternatives[0]
    selected_duration = float(selected.get("duration_s") or 0.0)
    selected_distance = float(selected.get("distance_m") or 0.0)

    picked: list[dict[str, Any]] = [selected]
    for alt in alternatives[1:]:
        duration_gap = abs(float(alt.get("duration_s") or 0.0) - selected_duration)
        distance_gap = abs(float(alt.get("distance_m") or 0.0) - selected_distance)
        if duration_gap <= 45.0 and distance_gap <= 150.0:
            continue
        picked.append(alt)
        if len(picked) >= 2:
            break
    return picked


async def build_routing_corridor_places(
    db: AsyncSession,
    *,
    geometry: list[list[float]],
    radius_m: int,
    categories: list[str],
    limit: int,
) -> RoutingCorridorPlacesOut:
    if len(geometry) < 2:
        incr_routing_corridor_places_request(mode="unknown", outcome="validation_error")
        raise AppError(ErrorCode.VALIDATION_ERROR, "geometry must contain at least 2 points")

    radius = max(30, min(int(radius_m), 1000))
    cat_set = {str(item).strip().lower() for item in categories if str(item).strip()}

    cache_payload = {
        "geometry": [[round(float(lng), 5), round(float(lat), 5)] for lng, lat in geometry],
        "radius_m": radius,
        "categories": sorted(cat_set),
        "limit": int(limit),
    }
    cache_key = _corridor_cache_key(cache_payload)
    cached = await _cache_get(cache_key)
    if cached is not None:
        incr_routing_corridor_places_request(mode="unknown", outcome="ok_cached")
        return RoutingCorridorPlacesOut.model_validate(cached)

    try:
        items = await _fetch_corridor_places(
            db,
            geometry=geometry,
            radius_m=radius,
            categories=cat_set,
            limit=max(1, min(int(limit), 50)),
        )
        payload = RoutingCorridorPlacesOut(
            items=items,
            meta={
                "count": len(items),
                "radius_m": radius,
                "categories": sorted(cat_set),
                "cached": False,
            },
        )
        await _cache_set(cache_key, payload.model_dump(mode="json"), ttl=max(120, int(settings.ROUTING_CACHE_TTL_SECONDS)))
    except Exception:
        incr_routing_corridor_places_request(mode="unknown", outcome="error")
        raise

    incr_routing_corridor_places_request(mode="unknown", outcome="ok")
    return payload


async def build_routing_preview(db: AsyncSession, payload: dict[str, Any]) -> RoutingPreviewOut:
    origin = payload["origin"]
    destination = payload["destination"]
    mode = str(payload.get("mode") or "voiture")
    options = payload.get("options") or {}

    preview_cache_payload = {
        "origin": {"lat": round(float(origin["lat"]), 5), "lng": round(float(origin["lng"]), 5)},
        "destination": {"lat": round(float(destination["lat"]), 5), "lng": round(float(destination["lng"]), 5)},
        "mode": mode,
        "options": options,
        "include_corridor_pois": bool(payload.get("include_corridor_pois", True)),
        "corridor_radius_m": int(payload.get("corridor_radius_m", 120)),
        "poi_categories": sorted({str(item).strip().lower() for item in payload.get("poi_categories", []) if str(item).strip()}),
        "poi_limit": int(payload.get("poi_limit", 8)),
        "landmarks_limit": int(payload.get("landmarks_limit", 3)),
    }
    preview_key = _preview_cache_key(preview_cache_payload)
    cached_preview = await _cache_get(preview_key)
    if cached_preview is not None:
        incr_routing_preview_cache_event(outcome="hit")
        incr_routing_preview_request(mode=mode, outcome="ok_cached")
        return RoutingPreviewOut.model_validate(cached_preview)
    incr_routing_preview_cache_event(outcome="miss")

    try:
        routing_result = await compute_routing(
            db,
            {
                "origin": origin,
                "destination": destination,
                "mode": mode,
                "options": options,
            },
        )
        alternatives = routing_result.get("alternatives") or []
        if not alternatives:
            raise AppError(ErrorCode.NOT_FOUND, "No route alternatives available")

        selected = alternatives[0]
        selected_duration = float(selected.get("duration_s") or 0.0)
        selected_distance = float(selected.get("distance_m") or 0.0)
        min_distance = min(float(item.get("distance_m") or 0.0) for item in alternatives)

        landmarks_limit = max(0, min(int(payload.get("landmarks_limit", 3)), 10))
        corridor_radius_m = max(30, min(int(payload.get("corridor_radius_m", 120)), 1000))
        poi_limit = max(1, min(int(payload.get("poi_limit", 8)), 30))
        requested_categories = {
            str(item).strip().lower()
            for item in payload.get("poi_categories", [])
            if str(item).strip()
        }

        route_landmarks: list[RoutingPreviewLandmark] = []
        useful_pois: list[RoutingPreviewPoi] = []
        if payload.get("include_corridor_pois", True):
            try:
                selected_pois = await _fetch_corridor_places(
                    db,
                    geometry=selected.get("geometry") or [],
                    radius_m=corridor_radius_m,
                    categories=requested_categories or DEFAULT_CORRIDOR_CATEGORIES,
                    limit=max(poi_limit, landmarks_limit),
                )
            except Exception:
                selected_pois = []
            useful_pois = selected_pois[:poi_limit]
            route_landmarks = _landmarks_from_pois(selected_pois, limit=landmarks_limit, radius_m=corridor_radius_m)

        candidate_alternatives = alternatives[:3]
        if mode == "pieton":
            candidate_alternatives = _pedestrian_candidate_alternatives(candidate_alternatives)

        preview_alternatives: list[RoutingPreviewAlternative] = []
        for alt in candidate_alternatives:
            rank = int(alt.get("rank") or (len(preview_alternatives) + 1))
            duration_s = float(alt.get("duration_s") or 0.0)
            distance_m = float(alt.get("distance_m") or 0.0)
            duration_delta = duration_s - selected_duration
            distance_delta = distance_m - selected_distance

            if rank == 1:
                if abs(distance_m - min_distance) < 1.0:
                    badge = "Option la plus rapide"
                else:
                    badge = "Option recommandee"
            else:
                badge = f"Alternative {_duration_delta_label(duration_delta)}"

            alt_landmarks: list[RoutingPreviewLandmark] = []
            if landmarks_limit > 0:
                try:
                    alt_pois = await _fetch_corridor_places(
                        db,
                        geometry=alt.get("geometry") or [],
                        radius_m=corridor_radius_m,
                        categories=DEFAULT_CORRIDOR_CATEGORIES,
                        limit=landmarks_limit,
                    )
                except Exception:
                    alt_pois = []
                alt_landmarks = _landmarks_from_pois(alt_pois, limit=landmarks_limit, radius_m=corridor_radius_m)

            preview_alternatives.append(
                RoutingPreviewAlternative(
                    rank=rank,
                    primary=rank == 1,
                    provider=str(alt.get("provider") or "unknown"),
                    geometry=alt.get("geometry") or [],
                    distance_m=round(distance_m, 2),
                    duration_s=round(duration_s, 2),
                    duration_delta_sec=round(duration_delta, 2),
                    distance_delta_m=round(distance_delta, 2),
                    duration_delta_label=_duration_delta_label(duration_delta),
                    distance_delta_label=_distance_delta_label(distance_delta),
                    score=float(alt.get("score") or 0.0),
                    confidence_score=float(alt.get("confidence_score") or 0.0),
                    badge=badge,
                    penalty_reasons=[str(item) for item in (alt.get("penalty_reasons") or [])],
                    landmarks_preview=alt_landmarks,
                )
            )

        selected_badge = preview_alternatives[0].badge if preview_alternatives else "Option recommandee"
        summary = RoutingPreviewSummary(
            duration_s=round(selected_duration, 2),
            distance_m=round(selected_distance, 2),
            duration_label=_format_duration_label(selected_duration),
            distance_label=_format_distance_label(selected_distance),
            route_label=selected_badge,
        )

        result = RoutingPreviewOut(
            mode=mode,
            selected_rank=1,
            summary=summary,
            alternatives=preview_alternatives,
            route_landmarks=route_landmarks,
            useful_pois=useful_pois,
            risk_summary=_risk_summary_from_alternative(selected),
            meta=RoutingPreviewMeta(
                cached=bool(routing_result.get("cached", False)),
                ranking_version=str(routing_result.get("ranking_version") or "v1_signals"),
                pedestrian_optimized=(mode == "pieton"),
            ),
        )
        await _cache_set(preview_key, result.model_dump(mode="json"), ttl=max(120, int(settings.ROUTING_CACHE_TTL_SECONDS)))
    except Exception:
        incr_routing_preview_request(mode=mode, outcome="error")
        raise

    observe_routing_preview_alternative_count(count=len(result.alternatives))
    if route_landmarks:
        incr_routing_landmark_preview_hits(mode=mode, count=len(route_landmarks))
    incr_routing_preview_request(mode=mode, outcome="ok")
    return result
