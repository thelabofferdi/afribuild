"""
Service de navigation vocale IA — Lewisnote API.

Fonctionnalités :
- Commande vocale → intent navigation → action → réponse vocale
- Configuration token realtime pour gpt-realtime-1.5
- Résumé vocal de trajet
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.privacy import NavigationSessionV1
from app.services.ai_pipeline import _post_json, synthesize_speech_with_meta, transcribe_audio_with_meta

logger = logging.getLogger(__name__)

_FALLBACK_RESPONSE = "Je n'ai pas compris votre commande. Veuillez réessayer."
_FALLBACK_RESPONSE_FON = "Un zɛ tɔn ɔ."  # approximation "Je ne comprends pas"


async def process_voice_navigation_command(
    audio_url: str,
    lang: str,
    session_id: str | None,
    db: AsyncSession,
) -> dict[str, Any]:
    """
    Transcrit un audio, extrait l'intent de navigation, exécute l'action
    et retourne une réponse vocale synthétisée.
    """
    provider_status = "ok"
    transcript = ""
    intent = "unknown"
    action_taken = "none"
    response_text = _FALLBACK_RESPONSE

    # 1. Transcription ASR
    try:
        asr_result = await transcribe_audio_with_meta(audio_url, lang)
        transcript = str(asr_result.get("transcript") or "").strip()
    except Exception:
        logger.warning("ASR failed for voice navigation command", exc_info=True)
        provider_status = "degraded"

    if not transcript:
        response_text = _FALLBACK_RESPONSE_FON if lang == "fon" else _FALLBACK_RESPONSE
        audio_b64 = await _synthesize_safe(response_text, lang)
        return {
            "transcript": "",
            "intent": "unknown",
            "action_taken": "none",
            "response_text": response_text,
            "audio_base64": audio_b64,
            "lang": lang,
            "provider_status": "degraded",
        }

    # 2. Extraction d'intent
    try:
        intent_result = await _extract_navigation_intent(transcript, lang)
        intent = intent_result.get("intent", "unknown")
        destination_hint = intent_result.get("destination_hint")
    except Exception:
        logger.warning("Intent extraction failed", exc_info=True)
        provider_status = "degraded"
        destination_hint = None

    # 3. Exécuter l'action selon l'intent
    try:
        if intent == "reroute" and session_id:
            from app.services.navigation_service import recompute_navigation  # noqa: PLC0415
            nav_session = await db.get(NavigationSessionV1, uuid.UUID(session_id))
            if nav_session:
                await recompute_navigation(db, user_id=nav_session.user_id, session_id=nav_session.session_id)
                response_text = "Recalcul de l'itinéraire en cours." if lang != "fon" else "Nɔ dò wɛ ɖe nu."
                action_taken = "rerouted"
        elif intent == "status" and session_id:
            nav_session = await db.get(NavigationSessionV1, uuid.UUID(session_id))
            if nav_session:
                eta = int(nav_session.last_eta_sec or 0)
                response_text = f"Vous êtes en navigation. ETA: {eta // 60} minutes." if lang != "fon" else f"ETA: {eta // 60} minute."
                action_taken = "status_reported"
        elif intent == "start_route" and destination_hint:
            response_text = f"Pour naviguer vers {destination_hint}, utilisez le bouton de démarrage." if lang != "fon" else f"Kɔ {destination_hint}."
            action_taken = "start_route_suggested"
        elif intent == "cancel" and session_id:
            response_text = "Navigation annulée." if lang != "fon" else "Navigation bɔ."
            action_taken = "cancel_suggested"
        else:
            response_text = "Commande reçue." if lang != "fon" else "Nɔ sè ɖo."
            action_taken = "acknowledged"
    except Exception:
        logger.warning("Action execution failed for intent=%s", intent, exc_info=True)
        provider_status = "degraded"

    # 4. Synthèse vocale de la réponse
    audio_b64 = await _synthesize_safe(response_text, lang)

    return {
        "transcript": transcript,
        "intent": intent,
        "action_taken": action_taken,
        "response_text": response_text,
        "audio_base64": audio_b64,
        "lang": lang,
        "provider_status": provider_status,
    }


async def _extract_navigation_intent(transcript: str, lang: str) -> dict[str, Any]:
    """Extrait l'intent de navigation depuis le texte transcrit."""
    prompt = (
        f"Extrait l'intent de navigation depuis ce texte en '{lang}': \"{transcript}\". "
        "Intents possibles: start_route, reroute, status, cancel, unknown. "
        'Réponds en JSON uniquement: {"intent": "...", "destination_hint": "..." or null, "confidence": 0.0-1.0}'
    )
    result = await _post_json(
        "chat/completions",
        {
            "model": settings.AI_DEFAULT_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 80,
        },
    )
    import json  # noqa: PLC0415
    content = result.get("choices", [{}])[0].get("message", {}).get("content", "{}")
    return json.loads(content.strip())


async def _synthesize_safe(text: str, lang: str) -> str | None:
    """Synthèse TTS avec fallback silencieux."""
    try:
        result = await synthesize_speech_with_meta(text, lang)
        return result.get("audio_base64")
    except Exception:
        logger.debug("TTS synthesis failed for voice navigation", exc_info=True)
        return None


async def get_realtime_voice_config() -> dict[str, Any]:
    """
    Retourne la configuration WebSocket pour gpt-realtime-1.5 avec token éphémère.
    Le client se connecte directement à l'API Lewisnote avec ce token.
    """
    base_url = settings.AI_API_BASE_URL.rstrip("/")

    try:
        result = await _post_json(
            "realtime/sessions",
            {"model": "gpt-realtime-1.5", "modalities": ["audio", "text"]},
        )
        token = result.get("client_secret", {}).get("value") or result.get("token") or ""
        expires_at = result.get("client_secret", {}).get("expires_at")
        return {
            "websocket_url": f"{base_url}/realtime",
            "ephemeral_token": token,
            "model": "gpt-realtime-1.5",
            "expires_at": expires_at,
            "provider_status": "ok",
        }
    except Exception:
        logger.warning("Failed to get realtime voice config", exc_info=True)
        return {
            "websocket_url": f"{base_url}/realtime",
            "ephemeral_token": None,
            "model": "gpt-realtime-1.5",
            "expires_at": None,
            "provider_status": "unavailable",
        }


async def generate_trip_vocal_summary(
    session_id: uuid.UUID,
    lang: str,
    db: AsyncSession,
) -> dict[str, Any]:
    """
    Génère un résumé vocal court d'un trajet terminé.
    """
    session = await db.get(NavigationSessionV1, session_id)
    if session is None:
        raise AppError(ErrorCode.NOT_FOUND, "Navigation session not found")

    duration_min = int((session.route_duration_s or 0) / 60)
    distance_km = round((session.route_distance_m or 0) / 1000, 1)
    reroute_count = int(session.reroute_count or 0)
    mode = str(session.route_mode or "voiture")

    context = (
        f"Trajet en {mode}, {distance_km} km, {duration_min} minutes. "
        f"Recalculs: {reroute_count}. Statut: {session.status}."
    )

    summary_text = f"Trajet de {distance_km} km effectué en {duration_min} minutes."
    provider_status = "ok"

    try:
        result = await _post_json(
            "chat/completions",
            {
                "model": settings.AI_DEFAULT_MODEL,
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            f"Génère un résumé vocal court (max 2 phrases) en '{lang}' "
                            f"pour ce trajet: {context}. "
                            f"Mentionne les recalculs si reroute_count > 0. Sois chaleureux."
                        ),
                    }
                ],
                "max_tokens": 100,
            },
        )
        summary_text = result.get("choices", [{}])[0].get("message", {}).get("content", summary_text).strip()
    except Exception:
        logger.warning("LLM trip summary failed, using fallback", exc_info=True)
        provider_status = "degraded"

    audio_b64 = await _synthesize_safe(summary_text, lang)

    return {
        "summary_text": summary_text,
        "audio_base64": audio_b64,
        "lang": lang,
        "session_id": str(session_id),
        "provider_status": provider_status,
    }
