from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.observability import incr_spatial_context_features_selected
from app.models.osm import OsmFeature
from app.models.spatial_context import NavigationCueV1, RouteContextFeatureV1, RouteContextSegmentV1, RouteContextV1
from app.services.spatial_math import (
    compute_side,
    cumulative_distances,
    derive_feature_category,
    distance_along_route_m,
    haversine_m,
    line_wkt,
    min_distance_to_geometry_m,
)


def segment_route(route: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    geometry = route.get("geometry") or []
    raw_steps = route.get("provider_steps") or []
    if raw_steps:
        output: list[dict[str, Any]] = []
        for idx, step in enumerate(raw_steps[: settings.SPATIAL_CONTEXT_MAX_SEGMENTS]):
            maneuver = step.get("maneuver") or {}
            location = maneuver.get("location") or []
            if isinstance(location, list) and len(location) >= 2:
                anchor_lng = float(location[0])
                anchor_lat = float(location[1])
            elif geometry:
                end_index = min(len(geometry) - 1, max(0, int(step.get("geometry_index_end") or 0)))
                anchor_lng = float(geometry[end_index][0])
                anchor_lat = float(geometry[end_index][1])
            else:
                anchor_lng = 0.0
                anchor_lat = 0.0
            output.append(
                {
                    "segment_index": idx,
                    "geometry_index_start": max(0, int(step.get("geometry_index_start") or 0)),
                    "geometry_index_end": max(0, int(step.get("geometry_index_end") or 0)),
                    "maneuver_type": str(maneuver.get("type") or "continue"),
                    "distance_m": float(step.get("distance_m") or 0.0),
                    "duration_s": float(step.get("duration_s") or 0.0),
                    "anchor_lat": anchor_lat,
                    "anchor_lng": anchor_lng,
                }
            )
        if output:
            return output

    if len(geometry) < 2:
        return []

    speed = {"moto": 11.0, "voiture": 13.5, "pieton": 1.3}.get(mode, 13.5)
    fallback: list[dict[str, Any]] = []
    for idx, (start, end) in enumerate(zip(geometry, geometry[1:])):
        if idx >= settings.SPATIAL_CONTEXT_MAX_SEGMENTS:
            break
        distance_m = haversine_m(float(start[1]), float(start[0]), float(end[1]), float(end[0]))
        duration_s = distance_m / speed if speed > 0 else distance_m
        maneuver_type = "continue"
        if idx == 0:
            maneuver_type = "depart"
        if idx == len(geometry) - 2:
            maneuver_type = "arrive"
        fallback.append(
            {
                "segment_index": idx,
                "geometry_index_start": idx,
                "geometry_index_end": idx + 1,
                "maneuver_type": maneuver_type,
                "distance_m": float(distance_m),
                "duration_s": float(duration_s),
                "anchor_lat": float(end[1]),
                "anchor_lng": float(end[0]),
            }
        )
    return fallback


async def fetch_route_features(
    db: AsyncSession,
    *,
    geometry: list[list[float]],
    segments: list[dict[str, Any]],
    corridor_radius_m: int,
) -> dict[int, list[dict[str, Any]]]:
    if len(geometry) < 2 or not segments:
        return {}

    wkt = line_wkt(geometry)
    query_limit = max(200, len(segments) * settings.SPATIAL_CONTEXT_MAX_FEATURES * 8)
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
                int(corridor_radius_m),
            )
        )
        .limit(query_limit)
    )
    rows = (await db.execute(stmt)).all()

    cumulative = cumulative_distances(geometry)
    anchors: list[tuple[int, float, float]] = [
        (int(segment["segment_index"]), float(segment["anchor_lat"]), float(segment["anchor_lng"]))
        for segment in segments
    ]

    by_segment: dict[int, list[dict[str, Any]]] = defaultdict(list)
    prev_anchor_lat = None
    prev_anchor_lng = None
    for feature, row_lat, row_lng in rows:
        lat = float(row_lat) if row_lat is not None else None
        lng = float(row_lng) if row_lng is not None else None
        if lat is None or lng is None:
            continue

        distance_to_route = min_distance_to_geometry_m(geometry, lat, lng)
        if distance_to_route > float(corridor_radius_m) * 1.25:
            continue

        best_segment = None
        best_anchor_dist = float("inf")
        best_anchor_coords = (None, None)
        for segment_index, anchor_lat, anchor_lng in anchors:
            d = haversine_m(lat, lng, anchor_lat, anchor_lng)
            if d < best_anchor_dist:
                best_anchor_dist = d
                best_segment = segment_index
                best_anchor_coords = (anchor_lat, anchor_lng)

        if best_segment is None:
            continue

        tags = feature.tags if isinstance(feature.tags, dict) else {}
        category = derive_feature_category(layer=feature.layer, tags=tags)
        distance_route_score = max(0.0, 1.0 - (distance_to_route / max(1.0, float(corridor_radius_m))))
        distance_anchor_score = max(0.0, 1.0 - (best_anchor_dist / max(1.0, float(corridor_radius_m) * 1.5)))
        layer_bonus = {
            "poi": 0.12,
            "transport": 0.09,
            "building": 0.04,
            "road": 0.05,
        }.get(str(feature.layer or "").strip().lower(), 0.0)
        score = max(0.0, min(1.0, (0.58 * distance_route_score) + (0.32 * distance_anchor_score) + layer_bonus))

        side = compute_side(
            prev_lat=prev_anchor_lat,
            prev_lng=prev_anchor_lng,
            lat=float(best_anchor_coords[0]) if best_anchor_coords[0] is not None else lat,
            lng=float(best_anchor_coords[1]) if best_anchor_coords[1] is not None else lng,
            poi_lat=lat,
            poi_lng=lng,
        )
        prev_anchor_lat = float(best_anchor_coords[0]) if best_anchor_coords[0] is not None else prev_anchor_lat
        prev_anchor_lng = float(best_anchor_coords[1]) if best_anchor_coords[1] is not None else prev_anchor_lng

        by_segment[best_segment].append(
            {
                "feature_ref": f"osm:{feature.osm_id}",
                "feature_name": str(feature.name or tags.get("name") or tags.get("brand") or f"POI {feature.osm_id}"),
                "feature_category": category,
                "side": side,
                "distance_to_route_m": round(distance_to_route, 3),
                "distance_to_anchor_m": round(best_anchor_dist, 3),
                "distance_along_route_m": round(distance_along_route_m(geometry, cumulative, lat, lng), 3),
                "score": round(score, 4),
                "payload": {
                    "lat": lat,
                    "lng": lng,
                    "layer": feature.layer,
                    "osm_type": feature.osm_type,
                },
            }
        )

    trimmed: dict[int, list[dict[str, Any]]] = {}
    for segment_index, items in by_segment.items():
        items.sort(key=lambda row: (-float(row["score"]), float(row["distance_to_anchor_m"])))
        kept = items[: max(1, int(settings.SPATIAL_CONTEXT_MAX_FEATURES))]
        trimmed[segment_index] = kept
        for item in kept:
            incr_spatial_context_features_selected(category=str(item.get("feature_category") or "unknown"))
    return trimmed


async def hydrate_context_payload(db: AsyncSession, context: RouteContextV1, *, cached: bool) -> dict[str, Any]:
    segments_rows = (
        await db.execute(
            select(RouteContextSegmentV1)
            .where(RouteContextSegmentV1.context_id == context.context_id)
            .order_by(RouteContextSegmentV1.segment_index.asc())
        )
    ).scalars().all()

    features_rows = (
        await db.execute(
            select(RouteContextFeatureV1)
            .where(RouteContextFeatureV1.context_id == context.context_id)
            .order_by(RouteContextFeatureV1.segment_index.asc(), RouteContextFeatureV1.score.desc())
        )
    ).scalars().all()

    features_by_segment: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for feature in features_rows:
        features_by_segment[int(feature.segment_index)].append(
            {
                "feature_ref": feature.feature_ref,
                "name": feature.feature_name,
                "category": feature.feature_category,
                "side": feature.side,
                "distance_to_route_m": float(feature.distance_to_route_m),
                "distance_to_anchor_m": float(feature.distance_to_anchor_m),
                "score": float(feature.score),
            }
        )

    segments_payload = []
    for segment in segments_rows:
        segments_payload.append(
            {
                "segment_index": int(segment.segment_index),
                "geometry_index_start": int(segment.geometry_index_start),
                "geometry_index_end": int(segment.geometry_index_end),
                "maneuver_type": segment.maneuver_type,
                "distance_m": float(segment.distance_m),
                "duration_s": float(segment.duration_s),
                "anchor_lat": float(segment.anchor_lat),
                "anchor_lng": float(segment.anchor_lng),
                "features": features_by_segment.get(int(segment.segment_index), []),
            }
        )

    return {
        "context_id": str(context.context_id),
        "route_hash": context.route_hash,
        "status": context.status,
        "mode": context.mode,
        "source": context.source,
        "corridor_radius_m": int(context.corridor_radius_m),
        "origin": context.origin,
        "destination": context.destination,
        "geometry": context.geometry or [],
        "segments": segments_payload,
        "generated_at": (context.updated_at or context.created_at).isoformat(),
        "cached": cached,
        "version": settings.SPATIAL_CONTEXT_ENGINE_VERSION,
    }


async def hydrate_cues_payload(db: AsyncSession, context_id, *, cached: bool) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(NavigationCueV1)
            .where(NavigationCueV1.context_id == context_id)
            .order_by(NavigationCueV1.cue_index.asc())
        )
    ).scalars().all()

    items = []
    for row in rows:
        payload = row.payload if isinstance(row.payload, dict) else {}
        items.append(
            {
                "cue_index": int(row.cue_index),
                "cue_type": row.cue_type,
                "segment_index": int(row.segment_index),
                "instruction_text": row.text,
                "speech_text": row.speech_text,
                "maneuver_point": payload.get("maneuver_point") or {"lat": 0.0, "lng": 0.0},
                "trigger_distance_m": float(row.trigger_distance_m),
                "confidence": float(row.confidence),
                "landmark": payload.get("landmark"),
                "source": payload.get("source") or "deterministic_v1",
            }
        )

    return {
        "context_id": str(context_id),
        "items": items,
        "version": settings.SPATIAL_CONTEXT_ENGINE_VERSION,
        "source": "deterministic_v1",
        "cached": cached,
    }


def distance_to_maneuver(cue: dict[str, Any], lat: float, lng: float) -> float:
    point = cue.get("maneuver_point") or {}
    point_lat = float(point.get("lat") or 0.0)
    point_lng = float(point.get("lng") or 0.0)
    return haversine_m(lat, lng, point_lat, point_lng)
