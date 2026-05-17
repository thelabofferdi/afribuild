from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.observability import (
    incr_spatial_context_cache_event,
    incr_spatial_context_cues_generated,
    incr_spatial_context_features_selected,
    incr_spatial_context_live_update,
    incr_spatial_context_prewarm,
    observe_spatial_context_latency,
)
from app.core.responses import ErrorCode
from app.models.privacy import NavigationSessionV1
from app.models.spatial_context import (
    NavigationCueV1,
    RouteContextFeatureV1,
    RouteContextSegmentV1,
    RouteContextV1,
)
from app.services.cue_generation_service import generate_navigation_cues
from app.services.routing_service import compute_routing
import app.services.spatial_context_payloads as spatial_context_payloads
from app.services.spatial_context_cache import (
    cues_cache_key,
    get_cache_payload,
    route_context_cache_key,
    set_cache_payload,
)
from app.services.spatial_math import (
    min_distance_to_geometry_m,
    route_hash,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_enabled() -> None:
    if not settings.SPATIAL_CONTEXT_ENGINE_ENABLED:
        raise AppError(ErrorCode.CONFLICT, "Spatial context engine disabled")


def _normalize_mode(value: str | None) -> str:
    mode = str(value or "voiture").strip().lower()
    if mode not in {"moto", "voiture", "pieton"}:
        return "voiture"
    return mode


async def prewarm_context(
    db: AsyncSession,
    *,
    origin: dict[str, float] | None = None,
    destination: dict[str, float] | None = None,
    mode: str = "voiture",
    session_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    corridor_radius_m: int | None = None,
) -> dict[str, Any]:
    _ensure_enabled()
    start = datetime.now(timezone.utc)
    try:
        resolved_mode = _normalize_mode(mode)
        radius_m = int(corridor_radius_m or settings.SPATIAL_CONTEXT_CORRIDOR_RADIUS_M)
        route: dict[str, Any]

        navigation_session: NavigationSessionV1 | None = None
        if session_id is not None:
            navigation_session = await db.get(NavigationSessionV1, session_id)
            if navigation_session is None:
                raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
            if user_id is not None and navigation_session.user_id != user_id:
                raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")
            origin = navigation_session.origin
            destination = navigation_session.destination
            resolved_mode = _normalize_mode(navigation_session.route_mode)
            route = {
                "geometry": navigation_session.route_geometry or [],
                "provider_steps": [],
                "maneuver_source": str(navigation_session.instructions_source or "fallback"),
            }
        else:
            if origin is None or destination is None:
                raise AppError(ErrorCode.VALIDATION_ERROR, "origin and destination are required")
            routing_result = await compute_routing(
                db,
                {
                    "origin": origin,
                    "destination": destination,
                    "mode": resolved_mode,
                    "options": {"alternatives": 1, "prefer_fastest": True},
                },
            )
            route = (routing_result.get("alternatives") or [{}])[0]

        geometry = route.get("geometry") or []
        if len(geometry) < 2:
            raise AppError(ErrorCode.VALIDATION_ERROR, "Route geometry unavailable")

        computed_route_hash = route_hash(
            geometry=geometry,
            mode=resolved_mode,
            corridor_radius_m=radius_m,
            version=settings.SPATIAL_CONTEXT_ENGINE_VERSION,
        )

        cache_key = route_context_cache_key(computed_route_hash)
        cached_payload = await get_cache_payload(cache_key)
        if cached_payload and cached_payload.get("context_id"):
            context_id = uuid.UUID(str(cached_payload["context_id"]))
            cached_context = await db.get(RouteContextV1, context_id)
            if cached_context and cached_context.expires_at > _utcnow():
                incr_spatial_context_cache_event(layer="redis", outcome="hit")
                incr_spatial_context_prewarm(outcome="cache_hit")
                if navigation_session is not None:
                    navigation_session.context_id = cached_context.context_id
                    navigation_session.context_version = settings.SPATIAL_CONTEXT_ENGINE_VERSION
                    navigation_session.context_status = cached_context.status
                    await db.commit()
                return {
                    "context_id": cached_context.context_id,
                    "route_hash": cached_context.route_hash,
                    "status": cached_context.status,
                    "cached": True,
                    "mode": cached_context.mode,
                    "expires_at": cached_context.expires_at,
                }

        incr_spatial_context_cache_event(layer="redis", outcome="miss")

        existing = (
            await db.execute(
                select(RouteContextV1)
                .where(
                    RouteContextV1.route_hash == computed_route_hash,
                    RouteContextV1.expires_at > _utcnow(),
                )
                .order_by(RouteContextV1.updated_at.desc())
                .limit(1)
            )
        ).scalars().first()
        if existing is not None:
            incr_spatial_context_cache_event(layer="postgres", outcome="hit")
            incr_spatial_context_prewarm(outcome="cache_hit")
            await set_cache_payload(
                cache_key,
                {
                    "context_id": str(existing.context_id),
                    "route_hash": existing.route_hash,
                    "status": existing.status,
                    "mode": existing.mode,
                    "expires_at": existing.expires_at.isoformat(),
                },
            )
            if navigation_session is not None:
                navigation_session.context_id = existing.context_id
                navigation_session.context_version = settings.SPATIAL_CONTEXT_ENGINE_VERSION
                navigation_session.context_status = existing.status
                await db.commit()
            return {
                "context_id": existing.context_id,
                "route_hash": existing.route_hash,
                "status": existing.status,
                "cached": True,
                "mode": existing.mode,
                "expires_at": existing.expires_at,
            }

        incr_spatial_context_cache_event(layer="postgres", outcome="miss")

        now = _utcnow()
        expires_at = now + timedelta(seconds=int(settings.SPATIAL_CONTEXT_CACHE_TTL_SECONDS))
        context = RouteContextV1(
            context_id=uuid.uuid4(),
            route_hash=computed_route_hash,
            session_id=session_id,
            mode=resolved_mode,
            origin=origin,
            destination=destination,
            geometry=geometry,
            corridor_radius_m=radius_m,
            status="warming",
            source="navigation_session" if session_id else "routing_compute",
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        db.add(context)
        await db.flush()

        segments = spatial_context_payloads.segment_route(route, resolved_mode)
        features_by_segment = await spatial_context_payloads.fetch_route_features(
            db,
            geometry=geometry,
            segments=segments,
            corridor_radius_m=radius_m,
        )

        await db.execute(delete(RouteContextSegmentV1).where(RouteContextSegmentV1.context_id == context.context_id))
        await db.execute(delete(RouteContextFeatureV1).where(RouteContextFeatureV1.context_id == context.context_id))
        await db.execute(delete(NavigationCueV1).where(NavigationCueV1.context_id == context.context_id))

        for segment in segments:
            db.add(
                RouteContextSegmentV1(
                    context_id=context.context_id,
                    segment_index=int(segment["segment_index"]),
                    geometry_index_start=int(segment["geometry_index_start"]),
                    geometry_index_end=int(segment["geometry_index_end"]),
                    maneuver_type=segment.get("maneuver_type"),
                    distance_m=float(segment.get("distance_m") or 0.0),
                    duration_s=float(segment.get("duration_s") or 0.0),
                    anchor_lat=float(segment.get("anchor_lat") or 0.0),
                    anchor_lng=float(segment.get("anchor_lng") or 0.0),
                )
            )

        for segment_index, items in features_by_segment.items():
            for item in items:
                db.add(
                    RouteContextFeatureV1(
                        context_id=context.context_id,
                        segment_index=int(segment_index),
                        feature_ref=str(item.get("feature_ref") or "unknown"),
                        feature_name=str(item.get("feature_name") or "POI"),
                        feature_category=str(item.get("feature_category") or "poi"),
                        side=str(item.get("side")) if item.get("side") is not None else None,
                        distance_to_route_m=float(item.get("distance_to_route_m") or 0.0),
                        distance_to_anchor_m=float(item.get("distance_to_anchor_m") or 0.0),
                        distance_along_route_m=float(item.get("distance_along_route_m") or 0.0),
                        score=float(item.get("score") or 0.0),
                        payload=item.get("payload") if isinstance(item.get("payload"), dict) else None,
                    )
                )

        cues = generate_navigation_cues(
            mode=resolved_mode,
            segments=segments,
            features_by_segment=features_by_segment,
            min_confidence=float(settings.SPATIAL_CONTEXT_CUE_MIN_CONFIDENCE),
        )
        for cue in cues:
            db.add(
                NavigationCueV1(
                    context_id=context.context_id,
                    segment_index=int(cue.get("segment_index") or 0),
                    cue_index=int(cue.get("cue_index") or 0),
                    cue_type=str(cue.get("cue_type") or "continue"),
                    text=str(cue.get("instruction_text") or "Continuez tout droit"),
                    speech_text=str(cue.get("speech_text") or cue.get("instruction_text") or "Continuez tout droit"),
                    confidence=float(cue.get("confidence") or 0.0),
                    trigger_distance_m=float(cue.get("trigger_distance_m") or 0.0),
                    payload={
                        "maneuver_point": cue.get("maneuver_point") or {"lat": 0.0, "lng": 0.0},
                        "landmark": cue.get("landmark"),
                        "source": cue.get("source") or "deterministic_v1",
                    },
                )
            )
        incr_spatial_context_cues_generated(outcome="ok", count=len(cues))

        context.status = "ready"
        context.updated_at = _utcnow()

        if navigation_session is not None:
            navigation_session.context_id = context.context_id
            navigation_session.context_version = settings.SPATIAL_CONTEXT_ENGINE_VERSION
            navigation_session.context_status = context.status

        await db.commit()

        prewarm_payload = {
            "context_id": str(context.context_id),
            "route_hash": context.route_hash,
            "status": context.status,
            "mode": context.mode,
            "expires_at": context.expires_at.isoformat(),
        }
        await set_cache_payload(cache_key, prewarm_payload)
        context_payload = await spatial_context_payloads.hydrate_context_payload(db, context, cached=False)
        cues_payload = await spatial_context_payloads.hydrate_cues_payload(db, context.context_id, cached=False)
        await set_cache_payload(route_context_cache_key(context.route_hash), prewarm_payload)
        await set_cache_payload(f"spatial_context:context:{context.context_id}", context_payload)
        await set_cache_payload(cues_cache_key(str(context.context_id), settings.SPATIAL_CONTEXT_ENGINE_VERSION), cues_payload)

        incr_spatial_context_prewarm(outcome="ok")
        return {
            "context_id": context.context_id,
            "route_hash": context.route_hash,
            "status": context.status,
            "cached": False,
            "mode": context.mode,
            "expires_at": context.expires_at,
        }
    except AppError:
        incr_spatial_context_prewarm(outcome="error")
        raise
    except Exception as exc:
        incr_spatial_context_prewarm(outcome="error")
        raise AppError(ErrorCode.INTERNAL_ERROR, "Failed to prewarm spatial context") from exc
    finally:
        observe_spatial_context_latency(endpoint="prewarm", seconds=(datetime.now(timezone.utc) - start).total_seconds())


async def get_context(db: AsyncSession, *, context_id: uuid.UUID) -> dict[str, Any]:
    _ensure_enabled()
    start = datetime.now(timezone.utc)
    try:
        cache_key = f"spatial_context:context:{context_id}"
        cached_payload = await get_cache_payload(cache_key)
        if cached_payload:
            cached_payload["cached"] = True
            incr_spatial_context_cache_event(layer="redis", outcome="hit")
            return cached_payload
        incr_spatial_context_cache_event(layer="redis", outcome="miss")

        context = await db.get(RouteContextV1, context_id)
        if context is None:
            raise AppError(ErrorCode.NOT_FOUND, "Spatial context not found")
        payload = await spatial_context_payloads.hydrate_context_payload(db, context, cached=False)
        await set_cache_payload(cache_key, payload)
        return payload
    finally:
        observe_spatial_context_latency(endpoint="context", seconds=(datetime.now(timezone.utc) - start).total_seconds())


async def get_context_cues(db: AsyncSession, *, context_id: uuid.UUID) -> dict[str, Any]:
    _ensure_enabled()
    start = datetime.now(timezone.utc)
    try:
        cache_key = cues_cache_key(str(context_id), settings.SPATIAL_CONTEXT_ENGINE_VERSION)
        cached_payload = await get_cache_payload(cache_key)
        if cached_payload:
            cached_payload["cached"] = True
            incr_spatial_context_cache_event(layer="redis", outcome="hit")
            return cached_payload
        incr_spatial_context_cache_event(layer="redis", outcome="miss")

        context = await db.get(RouteContextV1, context_id)
        if context is None:
            raise AppError(ErrorCode.NOT_FOUND, "Spatial context not found")

        payload = await spatial_context_payloads.hydrate_cues_payload(db, context_id, cached=False)
        await set_cache_payload(cache_key, payload)
        return payload
    finally:
        observe_spatial_context_latency(endpoint="cues", seconds=(datetime.now(timezone.utc) - start).total_seconds())

async def get_live_navigation_delta(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    lookahead: int = 3,
) -> dict[str, Any]:
    _ensure_enabled()
    start = datetime.now(timezone.utc)
    try:
        session = await db.get(NavigationSessionV1, session_id)
        if session is None:
            raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")
        if session.user_id != user_id:
            raise AppError(ErrorCode.FORBIDDEN, "Navigation session does not belong to user")

        if session.context_id is None:
            await prewarm_context(db, session_id=session.session_id, user_id=user_id)
            await db.refresh(session)
        if session.context_id is None:
            raise AppError(ErrorCode.NOT_FOUND, "Navigation context unavailable")

        cues_payload = await get_context_cues(db, context_id=session.context_id)
        cues = cues_payload.get("items") or []

        active_index = 0
        distance_to_next = None
        if cues and session.last_lat is not None and session.last_lng is not None:
            active_index = min(
                range(len(cues)),
                key=lambda idx: spatial_context_payloads.distance_to_maneuver(
                    cues[idx], float(session.last_lat), float(session.last_lng)
                ),
            )
            distance_to_next = spatial_context_payloads.distance_to_maneuver(
                cues[active_index], float(session.last_lat), float(session.last_lng)
            )

        next_cue = cues[active_index] if cues else None
        trigger_distance = float(next_cue.get("trigger_distance_m") or 0.0) if next_cue else 0.0
        should_announce = bool(distance_to_next is not None and distance_to_next <= trigger_distance)

        off_route_distance = None
        route_geometry = session.route_geometry or []
        if session.last_lat is not None and session.last_lng is not None and route_geometry:
            off_route_distance = min_distance_to_geometry_m(route_geometry, float(session.last_lat), float(session.last_lng))

        active_segment_index = int(next_cue.get("segment_index") or 0) if next_cue else 0
        window_end = max(active_index + 1, active_index + max(1, int(lookahead)))
        next_cues = cues[active_index:window_end]

        payload = {
            "type": "navigation_context",
            "session_id": str(session.session_id),
            "context_id": str(session.context_id),
            "active_cue_index": active_index,
            "active_segment_index": active_segment_index,
            "should_announce": should_announce,
            "off_route": bool(session.status == "off_route"),
            "off_route_distance_m": round(off_route_distance, 3) if off_route_distance is not None else None,
            "next_cues": next_cues,
            "generated_at": _utcnow().isoformat(),
        }
        incr_spatial_context_live_update(outcome="ok")
        return payload
    except AppError:
        incr_spatial_context_live_update(outcome="error")
        raise
    finally:
        observe_spatial_context_latency(endpoint="live", seconds=(datetime.now(timezone.utc) - start).total_seconds())


__all__ = [
    "get_context",
    "get_context_cues",
    "get_live_navigation_delta",
    "prewarm_context",
]
