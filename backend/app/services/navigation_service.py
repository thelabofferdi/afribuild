from __future__ import annotations

import hashlib
import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.observability import (
    incr_nav_guidance_announce,
    incr_nav_guidance_fallback,
    incr_nav_guidance_generation,
    incr_nav_guidance_landmark_hits,
    incr_nav_guidance_offroute,
)
from app.core.responses import ErrorCode
from app.models.osm import OsmFeature
from app.models.privacy import NavigationEventV1, NavigationSessionV1
from app.schemas.navigation import (
    NavigationInstruction,
    NavigationInstructionsOut,
    NavigationLandmark,
    NavigationManeuverPoint,
)
from app.services.routing_service import compute_routing
from app.services.spatial_context_service import get_context_cues, prewarm_context


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return earth_radius * (2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)))


def _route_length_m(geometry: list[list[float]] | list[tuple[float, float]] | None) -> float:
    if not geometry or len(geometry) < 2:
        return 0.0
    total = 0.0
    for previous, current in zip(geometry, geometry[1:]):
        total += _haversine_m(float(previous[1]), float(previous[0]), float(current[1]), float(current[0]))
    return total


def _route_duration_s(geometry: list[list[float]] | None, mode: str) -> float:
    distances = _route_length_m(geometry)
    speeds = {"moto": 11.0, "voiture": 13.5, "pieton": 1.3}
    return max(1.0, distances / speeds.get(mode, speeds["voiture"]))


def _confidence_summary(items: list[dict[str, Any]]) -> dict[str, int]:
    summary = {"high": 0, "medium": 0, "low": 0}
    for item in items:
        confidence = str(item.get("confidence") or "medium").lower()
        if confidence not in summary:
            confidence = "medium"
        summary[confidence] += 1
    return summary


def _instruction_distance_to_point(instruction: dict[str, Any], lat: float, lng: float) -> float:
    point = instruction.get("maneuver_point") or {}
    point_lat = float(point.get("lat") or 0.0)
    point_lng = float(point.get("lng") or 0.0)
    return _haversine_m(lat, lng, point_lat, point_lng)


_NAV_MODE_DEFAULT_SPEED_KPH: dict[str, float] = {"moto": 25.0, "voiture": 30.0, "pieton": 5.0}


def _bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Bearing en degrés [0, 360) de (lat1, lng1) vers (lat2, lng2)."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_lambda = math.radians(lng2 - lng1)
    x = math.sin(delta_lambda) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(delta_lambda)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def _closest_geometry_index(geometry: list[list[float]], lat: float, lng: float) -> int:
    """Retourne l'index du point géométrique le plus proche de (lat, lng)."""
    best_idx = 0
    best_dist = float("inf")
    for i, coord in enumerate(geometry):
        if isinstance(coord, (list, tuple)) and len(coord) >= 2:
            d = _haversine_m(lat, lng, float(coord[1]), float(coord[0]))
            if d < best_dist:
                best_dist = d
                best_idx = i
    return best_idx


def _off_route_distance_m(route_geometry: list[list[float]] | None, lat: float, lng: float) -> float | None:
    geometry = route_geometry or []
    if not geometry:
        return None
    distances = [
        _haversine_m(lat, lng, float(coord[1]), float(coord[0]))
        for coord in geometry
        if isinstance(coord, (list, tuple)) and len(coord) >= 2
    ]
    if not distances:
        return None
    return min(distances)


def _map_maneuver(raw_type: str, modifier: str | None) -> str:
    raw = str(raw_type or "continue").strip().lower()
    mod = str(modifier or "").strip().lower()

    if raw in {"arrive", "arrival"}:
        return "arrive"
    if raw == "depart":
        return "depart"
    if raw in {"roundabout", "rotary"}:
        return "roundabout_exit"
    if raw in {"uturn", "turn"} and mod == "uturn":
        return "u_turn"
    if raw in {"fork", "merge"}:
        if "left" in mod:
            return "keep_left"
        if "right" in mod:
            return "keep_right"
        return "continue"
    if raw == "turn":
        if mod in {"left", "sharp left"}:
            return "turn_left"
        if mod in {"right", "sharp right"}:
            return "turn_right"
        if mod == "slight left":
            return "slight_left"
        if mod == "slight right":
            return "slight_right"
    if raw == "continue":
        if mod == "left":
            return "keep_left"
        if mod == "right":
            return "keep_right"
    return "continue"


def _base_trigger_distance(mode: str) -> float:
    if mode == "pieton":
        return float(settings.NAV_GUIDANCE_PREANNOUNCE_DISTANCE_M_WALKING)
    return float(settings.NAV_GUIDANCE_PREANNOUNCE_DISTANCE_M_DRIVING)


def _trigger_distance_for_maneuver(mode: str, maneuver_type: str) -> float:
    base = _base_trigger_distance(mode)
    final_distance = float(settings.NAV_GUIDANCE_FINAL_ANNOUNCE_DISTANCE_M)

    if maneuver_type == "arrive":
        return max(final_distance, 15.0)
    if maneuver_type in {"continue", "depart"}:
        return max(final_distance + 5.0, base * 0.55)
    if maneuver_type in {"slight_left", "slight_right"}:
        return max(final_distance + 8.0, base * 0.75)
    return max(final_distance + 10.0, base)


def _confidence_for_step(source: str, maneuver_type: str, has_landmark: bool) -> str:
    if source == "fallback":
        return "low"
    if has_landmark and maneuver_type not in {"continue", "depart"}:
        return "high"
    if maneuver_type in {"turn_left", "turn_right", "keep_left", "keep_right", "roundabout_exit", "u_turn", "arrive"}:
        return "medium"
    return "low"


def _instruction_text(
    *,
    maneuver_type: str,
    street_name: str | None,
    landmark_name: str | None,
    exit_number: int | None,
) -> str:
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
        if exit_number is not None and exit_number > 0:
            text = f"Au rond-point, prenez la sortie {exit_number}"
        else:
            text = "Au rond-point, prenez la sortie indiquee"
    else:
        text = "Continuez tout droit"

    if street_name and maneuver_type not in {"arrive", "depart"}:
        text = f"{text} sur {street_name}"
    if landmark_name and maneuver_type not in {"arrive", "depart"}:
        text = f"{text} au niveau de {landmark_name}"
    return text


def _normalize_route_steps(route_geometry: list[list[float]], raw_steps: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    if raw_steps:
        return raw_steps
    if len(route_geometry) < 2:
        return []

    speed = {"moto": 11.0, "voiture": 13.5, "pieton": 1.3}.get(mode, 13.5)
    synthetic: list[dict[str, Any]] = []
    for idx, (start, end) in enumerate(zip(route_geometry, route_geometry[1:])):
        distance = _haversine_m(float(start[1]), float(start[0]), float(end[1]), float(end[0]))
        duration = distance / speed if speed > 0 else distance
        m_type = "continue"
        if idx == 0:
            m_type = "depart"
        if idx == len(route_geometry) - 2:
            m_type = "arrive"
        synthetic.append(
            {
                "leg_index": 0,
                "step_index": idx,
                "distance_m": float(distance),
                "duration_s": float(duration),
                "maneuver": {
                    "type": m_type,
                    "modifier": None,
                    "location": [float(end[0]), float(end[1])],
                    "exit": None,
                },
                "street_name": None,
                "destination_hint": None,
                "geometry_index_start": idx,
                "geometry_index_end": idx + 1,
            }
        )
    return synthetic


async def _find_landmark_near_maneuver(
    db: AsyncSession,
    *,
    lat: float,
    lng: float,
    maneuver_type: str,
    prev_lat: float | None = None,
    prev_lng: float | None = None,
) -> NavigationLandmark | None:
    if not settings.NAV_GUIDANCE_LANDMARKS_ENABLED:
        return None
    if maneuver_type in {"depart", "arrive", "continue"}:
        return None

    radius_m = max(20, int(settings.NAV_GUIDANCE_LANDMARK_RADIUS_M))
    query = (
        select(
            OsmFeature,
            func.ST_Y(func.ST_PointOnSurface(OsmFeature.geom)).label("lat"),
            func.ST_X(func.ST_PointOnSurface(OsmFeature.geom)).label("lng"),
        )
        .where(
            OsmFeature.layer != "road",
            func.ST_DWithin(
                func.ST_Transform(OsmFeature.geom, 3857),
                func.ST_Transform(func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326), 3857),
                radius_m,
            )
        )
        .limit(30)
    )
    rows = (await db.execute(query)).all()

    preferred_layers = {
        "poi": 0.15,
        "transport": 0.1,
        "building": 0.05,
        "landuse": 0.02,
    }
    best: tuple[float, NavigationLandmark] | None = None
    for feature, row_lat, row_lng in rows:
        name = str(feature.name or "").strip()
        if not name:
            continue
        f_lat = float(row_lat) if row_lat is not None else None
        f_lng = float(row_lng) if row_lng is not None else None
        if f_lat is None or f_lng is None:
            continue
        distance = _haversine_m(lat, lng, f_lat, f_lng)
        if distance > radius_m:
            continue
        score = max(0.0, 1.0 - (distance / max(radius_m, 1)))
        score += preferred_layers.get(str(feature.layer or "").strip().lower(), 0.0)
        if best is None or score > best[0]:
            # Calcul côté gauche/droite si on connaît le heading de déplacement
            side: str = "unknown"
            if prev_lat is not None and prev_lng is not None:
                heading = _bearing_deg(prev_lat, prev_lng, lat, lng)
                bearing_to_poi = _bearing_deg(lat, lng, f_lat, f_lng)
                delta = (bearing_to_poi - heading + 360.0) % 360.0
                if delta < 45.0 or delta > 315.0:
                    side = "ahead"
                elif delta < 180.0:
                    side = "right"
                else:
                    side = "left"
            landmark = NavigationLandmark(
                place_id=f"osm:{feature.osm_id}",
                name=name,
                category=str(feature.layer or "").strip().lower() or None,
                distance_m=round(distance, 3),
                side=side,
                confidence=max(0.0, min(1.0, score)),
            )
            best = (score, landmark)

    if best is None:
        return None
    landmark = best[1]
    if landmark.confidence < float(settings.NAV_GUIDANCE_MIN_LANDMARK_CONFIDENCE):
        return None
    return landmark


async def _build_navigation_instructions_payload(
    db: AsyncSession,
    *,
    route: dict[str, Any],
    mode: str,
    session_id: uuid.UUID | None = None,
) -> NavigationInstructionsOut:
    geometry = route.get("geometry") or []
    source = str(route.get("maneuver_source") or ("provider" if route.get("provider_steps") else "fallback"))
    raw_steps = _normalize_route_steps(geometry, route.get("provider_steps") or [], mode)

    instructions: list[NavigationInstruction] = []
    landmark_hits = 0
    landmark_misses = 0
    cumulative_m = 0.0
    prev_maneuver_lat: float | None = None
    prev_maneuver_lng: float | None = None
    for raw in raw_steps:
        maneuver = raw.get("maneuver") or {}
        maneuver_type = _map_maneuver(str(maneuver.get("type") or "continue"), maneuver.get("modifier"))
        step_distance = float(raw.get("distance_m") or 0.0)
        step_duration = float(raw.get("duration_s") or 0.0)

        # Reduce noisy micro-steps
        if maneuver_type == "continue" and step_distance < 25 and instructions:
            continue

        location = maneuver.get("location") or []
        if isinstance(location, list) and len(location) >= 2:
            point_lng = float(location[0])
            point_lat = float(location[1])
        elif geometry:
            end_idx = min(len(geometry) - 1, int(raw.get("geometry_index_end") or 0))
            point_lng = float(geometry[end_idx][0])
            point_lat = float(geometry[end_idx][1])
        else:
            point_lng = 0.0
            point_lat = 0.0

        street_name = str(raw.get("street_name") or "").strip() or None
        destination_hint = str(raw.get("destination_hint") or "").strip() or None
        exit_number = int(maneuver.get("exit")) if maneuver.get("exit") is not None else None

        landmark = await _find_landmark_near_maneuver(
            db,
            lat=point_lat,
            lng=point_lng,
            maneuver_type=maneuver_type,
            prev_lat=prev_maneuver_lat,
            prev_lng=prev_maneuver_lng,
        )
        landmark_expected = maneuver_type not in {"depart", "arrive", "continue"}
        if landmark is not None:
            landmark_hits += 1
            if session_id is not None:
                await _append_event(
                    db,
                    session_id=session_id,
                    event_type="landmark_attached",
                    payload={
                        "instruction_index": len(instructions),
                        "maneuver_type": maneuver_type,
                        "place_id": landmark.place_id,
                        "confidence": float(landmark.confidence),
                    },
                    commit=False,
                )
        elif landmark_expected:
            landmark_misses += 1

        landmark_name = landmark.name if landmark is not None else None
        confidence = _confidence_for_step(source, maneuver_type, landmark is not None)

        text = _instruction_text(
            maneuver_type=maneuver_type,
            street_name=street_name,
            landmark_name=landmark_name,
            exit_number=exit_number,
        )

        instruction = NavigationInstruction(
            index=len(instructions),
            leg_index=int(raw.get("leg_index") or 0),
            step_index=int(raw.get("step_index") or 0),
            maneuver_type=maneuver_type,
            modifier=str(maneuver.get("modifier")) if maneuver.get("modifier") is not None else None,
            distance_m=round(step_distance, 3),
            duration_s=round(step_duration, 3),
            street_name=street_name,
            destination_hint=destination_hint,
            geometry_index_start=max(0, int(raw.get("geometry_index_start") or 0)),
            geometry_index_end=max(0, int(raw.get("geometry_index_end") or 0)),
            trigger_distance_m=round(_trigger_distance_for_maneuver(mode, maneuver_type), 3),
            cumulative_distance_m=round(cumulative_m, 1),
            instruction_text=text,
            speech_text=text,
            confidence=confidence,
            maneuver_point=NavigationManeuverPoint(lat=point_lat, lng=point_lng),
            landmark=landmark,
        )
        instructions.append(instruction)
        cumulative_m += step_distance
        prev_maneuver_lat = point_lat
        prev_maneuver_lng = point_lng

    if not instructions and geometry:
        end = geometry[-1]
        fallback = NavigationInstruction(
            index=0,
            leg_index=0,
            step_index=0,
            maneuver_type="arrive",
            modifier=None,
            distance_m=round(_route_length_m(geometry), 3),
            duration_s=0.0,
            street_name=None,
            destination_hint=None,
            geometry_index_start=max(0, len(geometry) - 2),
            geometry_index_end=max(0, len(geometry) - 1),
            trigger_distance_m=float(settings.NAV_GUIDANCE_FINAL_ANNOUNCE_DISTANCE_M),
            instruction_text="Vous etes arrive a destination",
            speech_text="Vous etes arrive a destination",
            confidence="low",
            maneuver_point=NavigationManeuverPoint(lat=float(end[1]), lng=float(end[0])),
            landmark=None,
        )
        instructions.append(fallback)
        source = "fallback"

    if source != "provider":
        incr_nav_guidance_fallback(stage="instructions_build")
        if session_id is not None:
            await _append_event(
                db,
                session_id=session_id,
                event_type="guidance_fallback_used",
                payload={
                    "stage": "instructions_build",
                    "source": source,
                },
                commit=False,
            )

    if landmark_hits > 0:
        incr_nav_guidance_landmark_hits(outcome="hit", count=landmark_hits)
    if landmark_misses > 0:
        incr_nav_guidance_landmark_hits(outcome="miss", count=landmark_misses)

    resolved_source = "provider" if source == "provider" else "fallback"
    incr_nav_guidance_generation(source=resolved_source, outcome="ok")

    items = [instruction.model_dump(mode="json") for instruction in instructions]
    return NavigationInstructionsOut(
        items=instructions,
        version="v1_landmarks",
        source=resolved_source,
        confidence_summary=_confidence_summary(items),
    )


async def _append_event(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any] | None = None,
    commit: bool = True,
) -> None:
    db.add(
        NavigationEventV1(
            session_id=session_id,
            event_type=event_type,
            payload=payload,
            created_at=datetime.now(timezone.utc),
        )
    )
    if commit:
        await db.commit()


def _session_to_dict(session: NavigationSessionV1) -> dict[str, Any]:
    instructions = session.instructions_snapshot or []
    return {
        "id": str(session.session_id),
        "session_id": str(session.session_id),
        "user_id": str(session.user_id),
        "trip_id": str(session.trip_id) if session.trip_id is not None else None,
        "origin": session.origin,
        "destination": session.destination,
        "route_provider": session.route_provider,
        "status": session.status,
        "started_at": ensure_utc(session.started_at).isoformat(),
        "updated_at": ensure_utc(session.updated_at).isoformat(),
        "ended_at": ensure_utc(session.ended_at).isoformat() if session.ended_at else None,
        "current_index": int(session.current_index),
        "last_lat": float(session.last_lat) if session.last_lat is not None else None,
        "last_lng": float(session.last_lng) if session.last_lng is not None else None,
        "last_eta_sec": float(session.last_eta_sec) if session.last_eta_sec is not None else None,
        "reroute_count": int(session.reroute_count),
        "route_mode": session.route_mode,
        "route_geometry": session.route_geometry or [],
        "route_distance_m": float(session.route_distance_m) if session.route_distance_m is not None else None,
        "route_duration_s": float(session.route_duration_s) if session.route_duration_s is not None else None,
        "instructions_version": session.instructions_version,
        "instructions_source": session.instructions_source,
        "instructions_count": len(instructions),
        "active_instruction_index": int(session.active_instruction_index or 0),
        "last_announced_instruction_index": int(session.last_announced_instruction_index)
        if session.last_announced_instruction_index is not None
        else None,
        "last_progress_distance_m": float(session.last_progress_distance_m)
        if session.last_progress_distance_m is not None
        else None,
        "share_token": session.share_token,
        "share_expires_at": ensure_utc(session.share_expires_at).isoformat() if session.share_expires_at else None,
        "arrival_at": ensure_utc(session.arrival_at).isoformat() if session.arrival_at else None,
        "context_id": str(session.context_id) if session.context_id is not None else None,
        "context_version": session.context_version,
        "context_status": session.context_status,
    }


async def _refresh_session_instructions(
    db: AsyncSession,
    *,
    session: NavigationSessionV1,
    route: dict[str, Any],
    mode: str,
) -> None:
    payload = await _build_navigation_instructions_payload(
        db,
        route=route,
        mode=mode,
        session_id=session.session_id,
    )
    session.instructions_snapshot = [item.model_dump(mode="json") for item in payload.items]
    session.instructions_version = payload.version
    session.instructions_source = payload.source
    session.active_instruction_index = 0
    session.last_announced_instruction_index = None
    session.last_progress_distance_m = None


async def start_navigation_session(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    origin: dict[str, float],
    destination: dict[str, float],
    mode: str,
    route_options: dict[str, Any] | None = None,
    trip_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    routing_result = await compute_routing(
        db,
        {
            "origin": origin,
            "destination": destination,
            "mode": mode,
            "options": route_options or {"alternatives": 1, "prefer_fastest": True},
        },
    )
    route = (routing_result.get("alternatives") or [{}])[0]
    geometry = route.get("geometry") or []
    now = datetime.now(timezone.utc)
    session = NavigationSessionV1(
        user_id=user_id,
        trip_id=trip_id,
        origin=origin,
        destination=destination,
        route_provider=str(route.get("provider") or "routing_service"),
        status="active",
        started_at=now,
        updated_at=now,
        current_index=0,
        last_eta_sec=float(route.get("duration_s") or 0.0),
        reroute_count=0,
        route_mode=mode,
        route_geometry=geometry,
        route_distance_m=float(route.get("distance_m") or _route_length_m(geometry)),
        route_duration_s=float(route.get("duration_s") or _route_duration_s(geometry, mode)),
        instructions_snapshot=[],
        instructions_version="v1_landmarks",
        instructions_source=str(route.get("maneuver_source") or "fallback"),
        active_instruction_index=0,
        last_announced_instruction_index=None,
        last_progress_distance_m=None,
    )
    if session.session_id is None:
        session.session_id = uuid.uuid4()

    db.add(session)
    await db.flush()
    await _refresh_session_instructions(db, session=session, route=route, mode=mode)
    await db.commit()
    await db.refresh(session)
    if settings.SPATIAL_CONTEXT_ENGINE_ENABLED:
        try:
            await prewarm_context(
                db,
                session_id=session.session_id,
                user_id=user_id,
                mode=mode,
            )
            await db.refresh(session)
        except AppError:
            pass
        except Exception:
            pass
    await _append_event(db, session_id=session.session_id, event_type="started", payload={"mode": mode})
    return _session_to_dict(session)


async def get_navigation_session(db: AsyncSession, *, user_id: uuid.UUID, session_id: uuid.UUID) -> dict[str, Any]:
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
    if session.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")
    return _session_to_dict(session)


async def get_navigation_instructions(db: AsyncSession, *, user_id: uuid.UUID, session_id: uuid.UUID) -> dict[str, Any]:
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
    if session.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")

    items = session.instructions_snapshot or []
    payload = {
        "items": items,
        "version": str(session.instructions_version or "v1_landmarks"),
        "source": str(session.instructions_source or "fallback"),
        "confidence_summary": _confidence_summary(items),
    }
    return payload


async def get_navigation_guidance(db: AsyncSession, *, user_id: uuid.UUID, session_id: uuid.UUID) -> dict[str, Any]:
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
    if session.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")

    instructions = session.instructions_snapshot or []
    if settings.SPATIAL_CONTEXT_ENGINE_ENABLED and session.context_id is not None:
        try:
            cues_payload = await get_context_cues(db, context_id=session.context_id)
            cue_items = cues_payload.get("items") or []
            if cue_items:
                instructions = cue_items
        except AppError:
            pass
        except Exception:
            pass
    active_index = max(0, min(int(session.active_instruction_index or 0), max(0, len(instructions) - 1)))
    next_instruction = instructions[active_index] if instructions else None

    distance_to_next = None
    if next_instruction is not None and session.last_lat is not None and session.last_lng is not None:
        distance_to_next = _instruction_distance_to_point(next_instruction, float(session.last_lat), float(session.last_lng))

    off_route_distance = None
    if session.last_lat is not None and session.last_lng is not None:
        off_route_distance = _off_route_distance_m(session.route_geometry, float(session.last_lat), float(session.last_lng))

    trigger_distance = float(next_instruction.get("trigger_distance_m") or 0.0) if next_instruction else None
    should_announce = bool(
        distance_to_next is not None
        and trigger_distance is not None
        and distance_to_next <= trigger_distance
    )

    return {
        "active_instruction_index": active_index,
        "distance_to_next_maneuver_m": round(distance_to_next, 3) if distance_to_next is not None else None,
        "next_instruction": next_instruction,
        "should_announce": should_announce,
        "eta_remaining_s": float(session.last_eta_sec or session.route_duration_s or 0.0),
        "off_route_distance_m": round(off_route_distance, 3) if off_route_distance is not None else None,
        "off_route": session.status == "off_route",
        "status": session.status,
        "context_id": str(session.context_id) if session.context_id is not None else None,
    }


def build_turn_by_turn_instructions(route_geometry: list[list[float]] | None, mode: str) -> list[dict[str, Any]]:
    # Backward-compatible fallback helper kept for direct service use.
    geometry = route_geometry or []
    steps = _normalize_route_steps(geometry, [], mode)
    output: list[dict[str, Any]] = []
    for index, step in enumerate(steps):
        maneuver = step.get("maneuver") or {}
        maneuver_type = _map_maneuver(str(maneuver.get("type") or "continue"), maneuver.get("modifier"))
        output.append(
            {
                "index": index,
                "instruction": _instruction_text(
                    maneuver_type=maneuver_type,
                    street_name=step.get("street_name"),
                    landmark_name=None,
                    exit_number=maneuver.get("exit"),
                ),
                "distance_m": round(float(step.get("distance_m") or 0.0), 3),
                "maneuver": maneuver_type,
                "geometry_index": int(step.get("geometry_index_end") or 0),
            }
        )
    return output


async def update_navigation_position(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    lat: float,
    lng: float,
    speed_kph: float | None = None,
    heading_deg: float | None = None,
) -> dict[str, Any]:
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
    if session.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")

    now = datetime.now(timezone.utc)
    session.last_lat = lat
    session.last_lng = lng
    session.updated_at = now

    route_geometry = session.route_geometry or []
    off_route_distance = _off_route_distance_m(route_geometry, lat, lng)
    closest_geom_idx = _closest_geometry_index(route_geometry, lat, lng) if route_geometry else 0
    remaining_geometry = route_geometry[closest_geom_idx:] if route_geometry else []

    if off_route_distance is not None and off_route_distance > 150.0 and session.status != "off_route":
        session.status = "off_route"
        incr_nav_guidance_offroute()
        await _append_event(
            db,
            session_id=session_id,
            event_type="off_route",
            payload={"distance_m": round(off_route_distance, 3), "speed_kph": speed_kph, "heading_deg": heading_deg},
            commit=False,
        )
        reroute_count = int(session.reroute_count or 0)
        if settings.NAV_AUTO_REROUTE_ENABLED and reroute_count < 10:
            try:
                await recompute_navigation(
                    db,
                    user_id=user_id,
                    session_id=session_id,
                    increment_reroute_count=False,
                )
                await db.refresh(session)
                route_geometry = session.route_geometry or []
                off_route_distance = _off_route_distance_m(route_geometry, lat, lng)
                closest_geom_idx = _closest_geometry_index(route_geometry, lat, lng) if route_geometry else 0
                remaining_geometry = route_geometry[closest_geom_idx:] if route_geometry else []
            except Exception:
                pass

    instructions = session.instructions_snapshot or []
    should_announce = False
    next_instruction: dict[str, Any] | None = None
    distance_to_next = None

    if instructions:
        active_index = max(0, min(int(session.active_instruction_index or 0), len(instructions) - 1))
        next_instruction = instructions[active_index]
        distance_to_next = _instruction_distance_to_point(next_instruction, lat, lng)

        trigger_distance = float(next_instruction.get("trigger_distance_m") or 0.0)
        cooldown_seconds = int(settings.NAV_GUIDANCE_PROGRESS_COOLDOWN_SECONDS)
        in_cooldown = (
            session.last_progress_at is not None
            and (now - ensure_utc(session.last_progress_at)).total_seconds() < cooldown_seconds
            and session.last_announced_instruction_index == active_index
        )
        if distance_to_next <= trigger_distance and not in_cooldown:
            should_announce = True
            session.last_announced_instruction_index = active_index
            incr_nav_guidance_announce(mode=str(session.route_mode or "unknown"))
            await _append_event(
                db,
                session_id=session_id,
                event_type="instruction_announced",
                payload={
                    "instruction_index": active_index,
                    "distance_m": round(distance_to_next, 3),
                    "maneuver_type": next_instruction.get("maneuver_type"),
                },
                commit=False,
            )

        final_distance = float(settings.NAV_GUIDANCE_FINAL_ANNOUNCE_DISTANCE_M)
        if distance_to_next <= final_distance and active_index < len(instructions) - 1:
            session.active_instruction_index = active_index + 1
            next_instruction = instructions[session.active_instruction_index]
            distance_to_next = _instruction_distance_to_point(next_instruction, lat, lng)
            await _append_event(
                db,
                session_id=session_id,
                event_type="instruction_advanced",
                payload={"active_instruction_index": int(session.active_instruction_index)},
                commit=False,
            )

        effective_speed_kph = (
            float(speed_kph) if speed_kph is not None and float(speed_kph) > 1.0
            else _NAV_MODE_DEFAULT_SPEED_KPH.get(str(session.route_mode or "voiture"), 25.0)
        )
        remaining_distance_m = sum(
            float(s.get("distance_m") or 0.0) for s in instructions[active_index:]
        )
        speed_m_s = effective_speed_kph / 3.6
        session.last_eta_sec = max(1.0, remaining_distance_m / speed_m_s)
    else:
        session.last_eta_sec = max(1.0, float(session.route_duration_s or 1.0))

    if session.status == "off_route":
        session.last_eta_sec = float(session.last_eta_sec or 1.0) * 1.2

    session.last_progress_distance_m = distance_to_next
    session.last_progress_at = now

    await db.commit()
    await db.refresh(session)

    payload = _session_to_dict(session)
    payload["guidance"] = {
        "active_instruction_index": int(session.active_instruction_index or 0),
        "distance_to_next_maneuver_m": round(distance_to_next, 3) if distance_to_next is not None else None,
        "next_instruction": next_instruction,
        "should_announce": bool(should_announce),
        "off_route_distance_m": round(off_route_distance, 3) if off_route_distance is not None else None,
        "remaining_geometry": remaining_geometry,
    }
    return payload


async def recompute_navigation(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    increment_reroute_count: bool = True,
) -> dict[str, Any]:
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
    if session.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")
    if session.last_lat is None or session.last_lng is None:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Current position required")

    routing_result = await compute_routing(
        db,
        {
            "origin": {"lat": session.last_lat, "lng": session.last_lng},
            "destination": session.destination,
            "mode": session.route_mode,
            "options": {"alternatives": 1, "prefer_fastest": True},
        },
    )
    route = (routing_result.get("alternatives") or [{}])[0]
    geometry = route.get("geometry") or []

    if increment_reroute_count:
        session.reroute_count = int(session.reroute_count) + 1
    session.status = "active"
    session.route_provider = str(route.get("provider") or session.route_provider)
    session.route_geometry = geometry
    session.route_distance_m = float(route.get("distance_m") or _route_length_m(geometry))
    session.route_duration_s = float(route.get("duration_s") or _route_duration_s(geometry, session.route_mode))
    session.last_eta_sec = float(session.route_duration_s)
    session.current_index = 0
    session.updated_at = datetime.now(timezone.utc)

    await _refresh_session_instructions(db, session=session, route=route, mode=session.route_mode)

    await db.commit()
    await db.refresh(session)
    if settings.SPATIAL_CONTEXT_ENGINE_ENABLED:
        try:
            await prewarm_context(
                db,
                session_id=session.session_id,
                user_id=user_id,
                mode=str(session.route_mode),
            )
            await db.refresh(session)
        except AppError:
            pass
        except Exception:
            pass
    await _append_event(
        db,
        session_id=session_id,
        event_type="reroute",
        payload={
            "reroute_count": session.reroute_count,
            "incremented": bool(increment_reroute_count),
        },
    )
    return _session_to_dict(session)


async def arrive_navigation_session(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
) -> dict[str, Any]:
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
    if session.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")
    session.status = "arrived"
    session.ended_at = datetime.now(timezone.utc)
    session.arrival_at = session.ended_at
    session.last_eta_sec = 0.0
    session.updated_at = session.ended_at
    session.active_instruction_index = max(0, len(session.instructions_snapshot or []) - 1)
    await db.commit()
    await db.refresh(session)
    await _append_event(db, session_id=session_id, event_type="arrived", payload={"status": "arrived"})
    return _session_to_dict(session)


async def compute_shareable_eta(db: AsyncSession, *, user_id: uuid.UUID, session_id: uuid.UUID) -> dict[str, Any]:
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
    if session.user_id != user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")

    expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)
    token = hashlib.sha256(f"{session.session_id}:{session.user_id}:{expires_at.isoformat()}".encode("utf-8")).hexdigest()
    session.share_token = token[:32]
    session.share_expires_at = expires_at
    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)
    await _append_event(db, session_id=session_id, event_type="share_created", payload={"expires_at": expires_at.isoformat()})
    return {
        "share_id": session.share_token,
        "share_token": session.share_token,
        "expires_at": expires_at.isoformat(),
        "eta_sec": float(session.last_eta_sec or session.route_duration_s or 0.0),
        "progress_index": int(session.active_instruction_index or 0),
    }


async def get_shared_navigation_eta(db: AsyncSession, *, share_token: str) -> dict[str, Any]:
    row = (await db.execute(select(NavigationSessionV1).where(NavigationSessionV1.share_token == share_token))).scalars().first()
    if row is None or row.share_expires_at is None or ensure_utc(row.share_expires_at) < datetime.now(timezone.utc):
        raise AppError(ErrorCode.NOT_FOUND, "Shared navigation not found")
    return {
        "share_id": row.share_token,
        "eta_sec": float(row.last_eta_sec or row.route_duration_s or 0.0),
        "progress_index": int(row.active_instruction_index or 0),
        "status": row.status,
        "expires_at": ensure_utc(row.share_expires_at).isoformat(),
    }


async def list_navigation_sessions(db: AsyncSession, *, user_id: uuid.UUID, limit: int = 20) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(NavigationSessionV1)
            .where(NavigationSessionV1.user_id == user_id)
            .order_by(NavigationSessionV1.updated_at.desc())
            .limit(max(1, min(int(limit), 50)))
        )
    ).scalars().all()
    return [_session_to_dict(row) for row in rows]
