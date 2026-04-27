from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import math

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_optional_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.user import User
from app.schemas.routing import TrafficPredictRequest, TrafficPredictionOut
from app.services.routing_service import compute_routing
from app.services.ai_pipeline import _post_json
from app.services.route_risk_service import fetch_weather_for_bbox
from app.services.traffic_model_service import (
    get_eta_model_meta_with_online,
    predict_eta_duration,
    record_predict_online_metrics,
    resolve_canary_assignment,
)

router = APIRouter(prefix="/predict", tags=["predict"])


MODE_SPEED_M_S = {
    "moto": 11.0,
    "voiture": 13.5,
    "pieton": 1.3,
}


def _parse_departure_time(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)

    try:
        ts = datetime.fromisoformat(value)
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid departure_time") from exc
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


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


def _fallback_duration_sec(origin: dict, destination: dict, mode: str) -> float:
    distance_m = _haversine_m(origin["lat"], origin["lng"], destination["lat"], destination["lng"])
    speed = MODE_SPEED_M_S.get(mode, MODE_SPEED_M_S["voiture"])
    if speed <= 0:
        return max(distance_m, 1.0)
    return max(distance_m / speed, 1.0)


def _estimate_incident_count_from_route(route: dict) -> int:
    reasons = route.get("penalty_reasons") or []
    count = 0
    for item in reasons:
        text = str(item).strip().lower()
        if not text:
            continue
        if "incident" in text or "reports nearby" in text:
            count += 1
    return count


def _build_request_fingerprint(request: Request, body: TrafficPredictRequest) -> str:
    client_ip = ""
    if request.client is not None:
        client_ip = str(request.client.host or "").strip()
    user_agent = str(request.headers.get("user-agent") or "").strip()
    origin = body.origin
    destination = body.destination
    return (
        f"{client_ip}|{user_agent}|{body.mode}|"
        f"{origin.lat:.5f},{origin.lng:.5f}|{destination.lat:.5f},{destination.lng:.5f}"
    )


@router.post("/traffic", response_model=ApiResponse[TrafficPredictionOut])
@limiter.limit("40/minute")
async def predict_traffic(
    request: Request,
    body: TrafficPredictRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    routing_payload = {
        "origin": body.origin.model_dump(),
        "destination": body.destination.model_dump(),
        "mode": body.mode,
        "options": {
            "alternatives": 3,
            "avoid_categories": [],
            "prefer_fastest": True,
        },
    }
    routing_result = await compute_routing(db, routing_payload)
    alternatives = routing_result.get("alternatives") or []

    if alternatives:
        base_duration = min(max(float(route.get("duration_s", 1.0)), 1.0) for route in alternatives)
    else:
        base_duration = _fallback_duration_sec(
            routing_payload["origin"],
            routing_payload["destination"],
            body.mode,
        )

    departure = _parse_departure_time(body.departure_time)
    hour = departure.hour
    weekday = departure.weekday()

    if 7 <= hour < 10 or 17 <= hour < 20:
        time_factor = 1.25
        traffic_level = "high"
    elif 10 <= hour < 16:
        time_factor = 1.08
        traffic_level = "medium"
    elif 22 <= hour or hour < 5:
        time_factor = 0.92
        traffic_level = "low"
    else:
        time_factor = 1.0
        traffic_level = "medium"

    weekend_factor = 0.95 if weekday >= 5 else 1.0

    fallback_in_use = any(route.get("provider") == "fallback" for route in alternatives)
    provider_factor = 1.03 if fallback_in_use else 1.0

    predicted = max(1.0, base_duration * time_factor * weekend_factor * provider_factor)

    confidence = 0.78
    if fallback_in_use:
        confidence -= 0.14
    if body.departure_time is not None:
        confidence += 0.03
    if len(alternatives) >= 2:
        confidence += 0.04
    confidence = max(0.3, min(0.95, confidence))

    selected_alternative = min(
        alternatives,
        key=lambda route: max(float(route.get("duration_s", 1.0)), 1.0),
        default={},
    )
    incident_count_proxy = _estimate_incident_count_from_route(selected_alternative)

    model_prediction = predict_eta_duration(
        heuristic_duration_sec=predicted,
        heuristic_confidence_score=confidence,
        hour=hour,
        weekday=weekday,
        mode=body.mode,
        incident_count=incident_count_proxy,
        precipitation_mm=None,
        alternatives_count=max(1, len(alternatives)),
        provider_fallback_in_use=fallback_in_use,
    )

    user_id = str(user.id) if user is not None and getattr(user, "id", None) is not None else None
    canary_header_name = str(settings.TRAFFIC_MODEL_CANARY_HASH_HEADER or "X-Canary-Key")
    canary_assignment = resolve_canary_assignment(
        user_id=user_id,
        header_value=request.headers.get(canary_header_name),
        request_fingerprint=_build_request_fingerprint(request, body),
    )
    serving_arm = "model" if bool(canary_assignment.get("selected", False)) else "control_heuristic"

    if serving_arm == "model":
        final_predicted = max(1.0, float(model_prediction.get("predicted_travel_time_sec", predicted)))
        final_confidence = max(0.2, min(0.99, float(model_prediction.get("confidence_score", confidence))))
        final_model_version = str(model_prediction.get("model_version") or "heuristic_v0")
        final_fallback_used = bool(model_prediction.get("fallback_used", True))
    else:
        final_predicted = round(predicted, 2)
        final_confidence = round(confidence, 3)
        final_model_version = "heuristic_v0"
        final_fallback_used = True

    factors = {
        "base_duration_sec": round(base_duration, 2),
        "time_factor": time_factor,
        "weekend_factor": weekend_factor,
        "provider_factor": provider_factor,
        "departure_hour": hour,
        "weekday": weekday,
        "routing_cached": bool(routing_result.get("cached", False)),
        "incident_count_proxy": incident_count_proxy,
        "precipitation_mm": None,
    }
    model_factors = model_prediction.get("factors") or {}
    if isinstance(model_factors, dict):
        factors.update(model_factors)
    factors.update(
        {
            "serving_arm": serving_arm,
            "canary_enabled": bool(canary_assignment.get("enabled", False)),
            "canary_selected": bool(canary_assignment.get("selected", False)),
            "canary_bucket": canary_assignment.get("bucket"),
            "canary_threshold": int(canary_assignment.get("threshold") or 0),
            "canary_key_source": str(canary_assignment.get("key_source") or "none"),
        }
    )

    shadow = None
    if settings.TRAFFIC_MODEL_SHADOW_MODE:
        delta_sec = final_predicted - predicted
        shadow = {
            "enabled": True,
            "selected_source": "heuristic" if final_fallback_used else "model",
            "serving_arm": serving_arm,
            "canary": {
                "enabled": bool(canary_assignment.get("enabled", False)),
                "selected": bool(canary_assignment.get("selected", False)),
                "bucket": canary_assignment.get("bucket"),
                "threshold": int(canary_assignment.get("threshold") or 0),
                "key_source": str(canary_assignment.get("key_source") or "none"),
            },
            "heuristic": {
                "predicted_travel_time_sec": round(predicted, 2),
                "confidence_score": round(confidence, 3),
                "model_version": "heuristic_v0",
            },
            "selected": {
                "predicted_travel_time_sec": round(final_predicted, 2),
                "confidence_score": round(final_confidence, 3),
                "model_version": final_model_version,
                "fallback_used": final_fallback_used,
            },
            "delta_sec": round(delta_sec, 2),
            "delta_ratio": round(delta_sec / max(predicted, 1.0), 4),
        }

    out = TrafficPredictionOut(
        mode=body.mode,
        predicted_travel_time_sec=round(final_predicted, 2),
        confidence_score=round(final_confidence, 3),
        model_version=final_model_version,
        fallback_used=final_fallback_used,
        traffic_level=traffic_level,
        factors=factors,
        shadow=shadow,
        alternatives=alternatives if body.include_alternatives else [],
    )

    feature_coverage = 0.95
    if final_fallback_used:
        feature_coverage = 0.35
    elif fallback_in_use:
        feature_coverage = 0.55
    elif len(alternatives) <= 1:
        feature_coverage = 0.75

    await record_predict_online_metrics(
        fallback_used=final_fallback_used,
        feature_coverage=feature_coverage,
        error_proxy_sec=abs(final_predicted - predicted),
    )
    return ApiResponse(data=out)


@router.get("/traffic/meta", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def predict_traffic_meta(
    request: Request,
    user: User | None = Depends(get_optional_current_user),
):
    _ = (request, user)
    return ApiResponse(data=await get_eta_model_meta_with_online())


class LLMTrafficRequest(BaseModel):
    origin: dict = Field(..., description='{"lat": float, "lng": float}')
    destination: dict = Field(..., description='{"lat": float, "lng": float}')
    mode: str = "voiture"
    departure_time: str | None = None


@router.post("/traffic/llm", response_model=ApiResponse[dict])
@limiter.limit("10/minute")
async def predict_traffic_llm(
    request: Request,
    body: LLMTrafficRequest,
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Prédiction de trafic LLM-based via kimi-k2.5 en parallèle avec le modèle heuristique.
    Utile quand le modèle ML n'a pas encore de données suffisantes.
    """
    _ = (request, user)
    routing_payload = {
        "origin": body.origin,
        "destination": body.destination,
        "mode": body.mode,
        "options": {"alternatives": 1, "prefer_fastest": True},
    }

    departure = _parse_departure_time(body.departure_time)
    weekday_name = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"][departure.weekday()]

    # Exécuter routing + météo en parallèle
    try:
        routing_result, weather = await asyncio.gather(
            compute_routing(db, routing_payload),
            fetch_weather_for_bbox(
                min_lat=min(float(body.origin["lat"]), float(body.destination["lat"])),
                max_lat=max(float(body.origin["lat"]), float(body.destination["lat"])),
                min_lng=min(float(body.origin["lng"]), float(body.destination["lng"])),
                max_lng=max(float(body.origin["lng"]), float(body.destination["lng"])),
            ),
        )
    except Exception:
        routing_result = {"alternatives": []}
        weather = {"rain_mm_1h": 0.0, "condition": "unknown"}

    alternatives = routing_result.get("alternatives") or []
    base_duration = min(
        (float(r.get("duration_s", 600)) for r in alternatives),
        default=600.0,
    )
    incident_count = sum(
        1 for r in alternatives for reason in (r.get("penalty_reasons") or [])
        if "report" in str(reason).lower()
    )

    # Heuristique de référence
    hour = departure.hour
    if 7 <= hour < 10 or 17 <= hour < 20:
        time_factor, heuristic_traffic = 1.25, "high"
    elif 10 <= hour < 16:
        time_factor, heuristic_traffic = 1.08, "medium"
    else:
        time_factor, heuristic_traffic = 0.92, "low"
    heuristic_duration = max(1.0, base_duration * time_factor)

    # Prédiction LLM
    llm_prediction: dict = {
        "predicted_duration_s": heuristic_duration,
        "traffic_level": heuristic_traffic,
        "confidence": 0.5,
        "reasoning": "Fallback heuristique (LLM indisponible)",
        "provider_status": "degraded",
    }

    prompt = (
        f"Tu es un expert de la mobilité à Cotonou, Bénin. "
        f"Prédit le temps de trajet en voiture ({body.mode}) avec ces données:\n"
        f"- Distance estimée: {round(base_duration * 13.5 / 1000, 1)} km\n"
        f"- Durée base OSRM: {round(base_duration / 60, 1)} minutes\n"
        f"- Heure de départ: {hour}h, {weekday_name}\n"
        f"- Météo: {weather.get('condition', 'inconnue')}, pluie: {weather.get('rain_mm_1h', 0):.1f}mm/h\n"
        f"- Incidents signalés: {incident_count}\n"
        f"Réponds en JSON uniquement: "
        '{"predicted_duration_s": int, "traffic_level": "low|medium|high", "confidence": float, "reasoning": "max 1 phrase"}'
    )

    try:
        result = await _post_json(
            "chat/completions",
            {
                "model": settings.AI_LLM_TRAFFIC_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 150,
            },
        )
        import json  # noqa: PLC0415
        content = result.get("choices", [{}])[0].get("message", {}).get("content", "{}")
        parsed = json.loads(content.strip())
        llm_prediction = {
            "predicted_duration_s": max(1, int(parsed.get("predicted_duration_s", heuristic_duration))),
            "traffic_level": parsed.get("traffic_level", heuristic_traffic),
            "confidence": max(0.0, min(1.0, float(parsed.get("confidence", 0.6)))),
            "reasoning": str(parsed.get("reasoning", ""))[:200],
            "provider_status": "ok",
        }
    except Exception:
        pass

    recommended = "llm" if llm_prediction.get("provider_status") == "ok" else "heuristic"

    return ApiResponse(data={
        "llm_prediction": llm_prediction,
        "heuristic_prediction": {
            "predicted_duration_s": round(heuristic_duration, 1),
            "traffic_level": heuristic_traffic,
            "confidence": 0.7,
            "provider_status": "ok",
        },
        "recommended": recommended,
        "weather": weather,
        "departure_hour": hour,
        "weekday": weekday_name,
    })
