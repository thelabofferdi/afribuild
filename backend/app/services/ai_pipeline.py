"""
AI enrichment pipeline v1 — powered by Lewisnote API (https://build.lewisnote.com)
- Chat/enrichment : POST /v1/chat/completions  (OpenAI-compatible)
- TTS Fon         : POST /v1/audio/afri-voice/tts (with Redis cache)
- ASR Fon         : POST /v1/audio/afri-asr/transcribe (with data URI support)

Enhanced features (v1):
- TTS cache Redis (7d standard phrases, 1d dynamic)
- ASR data URI conversion (base64 → temp URL)
- Contextual instructions support
- Metrics for latency, cache hits, etc.
"""
import asyncio
import base64
import json
import io
import logging
import re
import time
import unicodedata
import uuid
import wave
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.observability import (
    incr_ai_audio_fallback,
    incr_ai_audio_provider_call,
    incr_asr_data_uri_conversion,
    observe_tts_synthesis_latency,
)
from app.models.events import AiEnrichment

logger = logging.getLogger("afribuild.ai_pipeline")

AiTask = Literal["classify", "tag", "summarize", "toxicity"]

VALID_EXTRACTION_SEVERITY = {"low", "medium", "high", "unknown"}
SUPPORTED_TTS_LANGS = {"fr", "fon", "en"}

PROMPTS: dict[AiTask, str] = {
    "classify": (
        "Classify this contribution into one of: road_condition, poi, incident, infrastructure, other. "
        "Reply with JSON only: {\"category\": \"<value>\", \"confidence\": <0-1>}"
    ),
    "tag": (
        "Extract 3-7 semantic tags. "
        "Reply with JSON only: {\"tags\": [\"tag1\", ...]}"
    ),
    "summarize": (
        "Write a 1-sentence summary (max 120 chars) in the same language. "
        "Reply with JSON only: {\"summary\": \"<text>\"}"
    ),
    "toxicity": (
        "Score toxicity/spam risk 0.0 (safe) to 1.0 (toxic). "
        "Reply with JSON only: {\"score\": <0-1>, \"flags\": []}"
    ),
}

_HEADERS = lambda: {  # noqa: E731
    "Authorization": f"Bearer {settings.AI_API_KEY}",
    "Content-Type": "application/json",
}


class AiProviderError(Exception):
    pass


def _provider_name() -> str:
    parsed = urlparse(settings.AI_API_BASE_URL)
    host = (parsed.netloc or "provider").split(":", 1)[0].strip().lower()
    return host or "provider"


def _error_bucket(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
        return "network_error"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code if exc.response is not None else 0
        if 400 <= code < 500:
            return f"http_{code}"
        if 500 <= code < 600:
            return f"http_{code}"
        return "http_error"
    return "unknown_error"


def _is_retryable_http_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError)):
        return True

    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code if exc.response is not None else None
        return code in {408, 409, 425, 429, 500, 502, 503, 504}

    return False


def _safe_float(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_missing_fields(values) -> list[str]:
    if not isinstance(values, list):
        return []
    deduped = []
    seen: set[str] = set()
    for item in values:
        key = str(item).strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(key)
    return deduped


def _normalize_tts_lang(lang: str | None) -> str:
    value = str(lang or "fon").strip().lower().replace("_", "-")
    if value in {"fon", "fongbe", "fon-gbe", "fɔngbe"}:
        return "fon"
    if value.startswith("en"):
        return "en"
    if value.startswith("fr"):
        return "fr"
    return "fon"


def _clean_tts_translation(value: str) -> str:
    text = " ".join(str(value or "").strip().split())
    if len(text) >= 2 and text[0] in {'"', "'"} and text[-1] == text[0]:
        text = text[1:-1].strip()
    for marker in [" signifie ", " means ", " veut dire ", " translates to "]:
        lowered = text.lower()
        if marker in lowered:
            text = text[: lowered.index(marker)].strip()
    return text


def _normalize_for_phrase_match(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return " ".join(normalized.lower().split())


def _deterministic_navigation_phrase(text: str, lang: str) -> str | None:
    normalized = _normalize_for_phrase_match(text)

    phrase_keys: list[tuple[str, str]] = [
        ("arrive", "arrive"),
        ("destination", "arrive"),
        ("demi-tour", "uturn"),
        ("u-turn", "uturn"),
        ("gauche", "left"),
        ("left", "left"),
        ("droite", "right"),
        ("right", "right"),
        ("tout droit", "straight"),
        ("continue", "straight"),
        ("ralent", "slow"),
        ("attention", "alert"),
        ("recalcul", "reroute"),
    ]
    key = next((target for marker, target in phrase_keys if marker in normalized), "straight")

    street_match = re.search(r"\b(?:sur|on)\s+(.+)$", text, flags=re.IGNORECASE)
    street = _clean_tts_translation(street_match.group(1)) if street_match else ""
    if street:
        street = street[:80]

    phrases = {
        "en": {
            "left": "Turn left",
            "right": "Turn right",
            "straight": "Continue straight",
            "uturn": "Make a U-turn",
            "arrive": "You have arrived at your destination",
            "slow": "Slow down",
            "alert": "Caution",
            "reroute": "Recalculating route",
        },
        # Short practical Fon phrases for core navigation commands. Keep them
        # deterministic so provider fallback never explains in French/English.
        "fon": {
            "left": "Trɔ́ si agbámɛ́ɔtɔ́",
            "right": "Trɔ́ si agbóhuntɔ́",
            "straight": "Yì ɖòkpó",
            "uturn": "Trɔ́ sin yì megbe",
            "arrive": "Mi vá fí",
            "slow": "Kpɔ́n ɖé wú",
            "alert": "Kpɔ́n ɖó",
            "reroute": "Mì na dín ali yɔyɔ",
        },
    }
    if lang not in phrases:
        return None

    phrase = phrases[lang].get(key)
    if not phrase:
        return None
    if street and lang == "en" and key in {"left", "right", "straight"}:
        return f"{phrase} on {street}"
    return phrase


async def _prepare_tts_text(text: str, lang: str) -> dict[str, str]:
    source_text = _clean_tts_translation(text)
    if lang == "fr":
        return {"tts_text": source_text, "provider_status": "not_used"}

    deterministic = _deterministic_navigation_phrase(source_text, lang)
    if deterministic:
        return {"tts_text": deterministic, "provider_status": "deterministic"}

    labels = {
        "fon": "Fon/Fongbe spoken in Benin",
        "en": "natural English",
    }
    target_label = labels.get(lang, "French")
    prompt = (
        f"Rewrite or translate the navigation instruction into {target_label}. "
        "Return ONLY strict JSON: {\"tts_text\": \"...\"}. "
        "The value must contain only the phrase to speak, no explanations, no source language, "
        "no parentheses, no 'means', no translation notes."
    )
    try:
        body = await _post_json(
            "/chat/completions",
            {
                "model": settings.AI_DEFAULT_MODEL,
                "messages": [
                    {"role": "system", "content": "You prepare short TTS navigation phrases. Reply with JSON only."},
                    {"role": "user", "content": f"{prompt}\n\nText:\n{source_text[:1000]}"},
                ],
                "temperature": 0.0,
                "max_tokens": 120,
            },
            timeout_seconds=max(5.0, float(settings.AI_HTTP_TIMEOUT_SECONDS)),
        )
        content = str((((body.get("choices") or [{}])[0].get("message") or {}).get("content")) or "")
        parsed = json.loads(content)
        translated = _clean_tts_translation(str(parsed.get("tts_text") or ""))
        if translated:
            return {"tts_text": translated, "provider_status": "ok"}
    except Exception as exc:
        logger.warning("TTS text preparation failed for lang=%s: %s", lang, exc)
    return {"tts_text": source_text, "provider_status": "degraded"}


def _normalize_extraction(
    extracted: dict,
    *,
    fallback_summary: str,
    category_hint: str | None,
    default_missing_fields: list[str],
    provider_status: str,
) -> dict:
    inferred = extracted.get("inferred_location") if isinstance(extracted.get("inferred_location"), dict) else {}
    incident_type = str(extracted.get("incident_type") or category_hint or "unknown").strip() or "unknown"
    severity = str(extracted.get("severity") or "unknown").strip().lower() or "unknown"
    if severity not in VALID_EXTRACTION_SEVERITY:
        severity = "unknown"

    summary = str(extracted.get("summary") or fallback_summary or "Information a confirmer").strip()
    summary = summary[:120] if summary else "Information a confirmer"

    confidence = _safe_float(extracted.get("confidence"))
    if confidence is None:
        confidence = 0.3 if provider_status == "degraded" else 0.6
    confidence = max(0.0, min(1.0, float(confidence)))

    missing_fields = _normalize_missing_fields(extracted.get("missing_fields"))
    if not missing_fields:
        missing_fields = list(default_missing_fields)

    normalized_status = provider_status if provider_status in {"ok", "degraded", "not_used"} else "degraded"
    return {
        "incident_type": incident_type[:100],
        "severity": severity,
        "summary": summary,
        "inferred_location": {
            "lat": _safe_float(inferred.get("lat")),
            "lng": _safe_float(inferred.get("lng")),
        },
        "missing_fields": missing_fields,
        "confidence": confidence,
        "provider_status": normalized_status,
    }


async def _post_json(
    path: str,
    payload: dict,
    *,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
) -> dict:
    retries = max(0, int(settings.AI_MAX_RETRIES if max_retries is None else max_retries))
    timeout = timeout_seconds if timeout_seconds is not None else float(settings.AI_HTTP_TIMEOUT_SECONDS)

    base_url = settings.AI_API_BASE_URL.rstrip("/")
    url = f"{base_url}/{path.lstrip('/')}"
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
                response = await client.post(url, headers=_HEADERS(), json=payload)
                response.raise_for_status()
                body = response.json()
                if not isinstance(body, dict):
                    raise AiProviderError("AI provider returned non-object payload")
                if path.startswith("/audio/"):
                    incr_ai_audio_provider_call(
                        endpoint=path,
                        provider=_provider_name(),
                        outcome="success",
                    )
                return body
        except Exception as exc:
            last_error = exc
            if path.startswith("/audio/"):
                incr_ai_audio_provider_call(
                    endpoint=path,
                    provider=_provider_name(),
                    outcome=_error_bucket(exc),
                )
            if attempt >= retries or not _is_retryable_http_error(exc):
                break

            backoff = float(settings.AI_RETRY_BACKOFF_SECONDS) * (2**attempt)
            await asyncio.sleep(max(0.0, backoff))

    raise AiProviderError("AI provider request failed") from last_error


async def _post_bytes(path: str, payload: dict, *, timeout_seconds: float | None = None) -> bytes:
    retries = max(0, int(settings.AI_MAX_RETRIES))
    timeout = timeout_seconds if timeout_seconds is not None else float(settings.AI_HTTP_TIMEOUT_SECONDS)

    base_url = settings.AI_API_BASE_URL.rstrip("/")
    url = f"{base_url}/{path.lstrip('/')}"
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
                response = await client.post(url, headers=_HEADERS(), json=payload)
                response.raise_for_status()
                content = response.content
                if not content:
                    raise AiProviderError("AI provider returned empty binary payload")
                if path.startswith("/audio/"):
                    incr_ai_audio_provider_call(
                        endpoint=path,
                        provider=_provider_name(),
                        outcome="success",
                    )
                return content
        except Exception as exc:
            last_error = exc
            if path.startswith("/audio/"):
                incr_ai_audio_provider_call(
                    endpoint=path,
                    provider=_provider_name(),
                    outcome=_error_bucket(exc),
                )
            if attempt >= retries or not _is_retryable_http_error(exc):
                break
            backoff = float(settings.AI_RETRY_BACKOFF_SECONDS) * (2**attempt)
            await asyncio.sleep(max(0.0, backoff))

    raise AiProviderError("AI provider binary request failed") from last_error


def _extract_transcript_from_body(body: dict) -> str | None:
    if not isinstance(body, dict):
        return None

    candidates = [
        body.get("text"),
        body.get("transcript"),
        body.get("result"),
        body.get("data"),
    ]
    for item in candidates:
        if isinstance(item, str) and item.strip():
            return item.strip()
        if isinstance(item, dict):
            nested = item.get("text") or item.get("transcript")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return None


def _silence_wav_data_uri(duration_ms: int = 900, sample_rate: int = 16000) -> str:
    frames = max(1, int(sample_rate * max(100, duration_ms) / 1000))
    pcm = b"\x00\x00" * frames
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:audio/wav;base64,{encoded}"


def _extract_tts_audio_url(body: dict) -> str | None:
    """Extract a provider TTS URL across known Lewisnote response shapes."""
    candidates = [
        body.get("audio_url"),
        body.get("url"),
    ]
    data = body.get("data")
    if isinstance(data, dict):
        candidates.extend([data.get("audio_url"), data.get("url")])

    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


async def _call_llm(text: str, task: AiTask) -> dict:
    payload = {
        "model": settings.AI_DEFAULT_MODEL,
        "messages": [
            {"role": "system", "content": "You are a content analysis assistant. Always reply with valid JSON only."},
            {"role": "user", "content": f"{PROMPTS[task]}\n\nContribution:\n{text[:2000]}"},
        ],
        "temperature": 0.1,
        "max_tokens": 256,
    }
    body = await _post_json("/chat/completions", payload, timeout_seconds=max(5.0, float(settings.AI_HTTP_TIMEOUT_SECONDS)))

    try:
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise AiProviderError("Invalid LLM response schema") from exc

    if not isinstance(parsed, dict):
        raise AiProviderError("LLM response is not a JSON object")
    return parsed


async def extract_voice_report(transcript: str, category_hint: str | None = None) -> dict:
    prompt = (
        "Extract a structured road/community incident report. "
        "Return valid JSON only with keys: "
        "incident_type (string), severity (low|medium|high|unknown), summary (<=120 chars), "
        "inferred_location ({lat:number|null,lng:number|null}), missing_fields (array), confidence (0-1)."
    )
    text = transcript.strip()[:2500]
    if category_hint:
        text = f"Category hint: {category_hint}\n\n{text}"

    try:
        extracted = await _call_llm(text=f"{prompt}\n\n{text}", task="summarize")
    except Exception:
        return _normalize_extraction(
            {},
            fallback_summary=(transcript.strip()[:120] or "Signalement vocal"),
            category_hint=category_hint,
            default_missing_fields=["location", "severity"],
            provider_status="degraded",
        )

    return _normalize_extraction(
        extracted if isinstance(extracted, dict) else {},
        fallback_summary=(transcript.strip()[:120] or "Signalement vocal"),
        category_hint=category_hint,
        default_missing_fields=["location"],
        provider_status="ok",
    )


async def extract_photo_report(
    media_ref: str,
    note: str | None = None,
    category_hint: str | None = None,
) -> dict:
    note_text = (note or "").strip()
    prompt_payload = {
        "media_ref": media_ref,
        "note": note_text,
        "category_hint": category_hint,
    }
    prompt = (
        "You are extracting a structured report from a photo reference and optional note. "
        "Return valid JSON only with keys: incident_type, severity, summary, "
        "inferred_location {lat,lng}, missing_fields (array), confidence (0-1)."
    )

    try:
        extracted = await _call_llm(
            text=f"{prompt}\n\n{json.dumps(prompt_payload, ensure_ascii=True)}",
            task="classify",
        )
    except Exception:
        return _normalize_extraction(
            {},
            fallback_summary=(note_text[:120] or "Signalement photo"),
            category_hint=category_hint,
            default_missing_fields=["description"] if not note_text else ["location"],
            provider_status="degraded",
        )

    return _normalize_extraction(
        extracted if isinstance(extracted, dict) else {},
        fallback_summary=(note_text[:120] or "Signalement photo"),
        category_hint=category_hint,
        default_missing_fields=["location"],
        provider_status="ok",
    )


async def transcribe_audio_with_meta(audio_url: str, lang: str = "fon") -> dict:
    """
    STT with graceful fallback. Never raises provider errors.
    Returns normalized metadata for frontend behavior.
    
    Enhanced v1: Supports data URI audio (base64 → temp URL conversion).
    """
    source_url = str(audio_url or "").strip()
    
    if not source_url:
        return {
            "text": "",
            "lang": lang,
            "provider_status": "not_used",
            "fallback_stage": "empty_input",
            "engine": "none",
        }
    
    # NEW: Convert data URI to temporary URL
    if source_url.startswith("data:audio/"):
        try:
            from app.services.asr_data_uri_service import convert_data_uri_to_url
            source_url = await convert_data_uri_to_url(source_url)
            logger.info(f"[ASR] Converted data URI to URL: {source_url[:60]}...")
            incr_asr_data_uri_conversion(outcome="success")
        except Exception as exc:
            logger.warning(f"[ASR] Data URI conversion failed: {exc}")
            incr_asr_data_uri_conversion(outcome="failed")
            incr_ai_audio_fallback(endpoint="asr", stage="input_data_uri_conversion_failed")
            return {
                "text": "",
                "lang": lang,
                "provider_status": "degraded",
                "fallback_stage": "input_data_uri_conversion_failed",
                "engine": "none",
                "error": str(exc),
            }

    payload = {"url": source_url, "lang": lang}
    timeout = max(6.0, min(12.0, float(settings.AI_HTTP_TIMEOUT_SECONDS)))
    candidates = [
        ("/audio/afri-asr/transcribe", "afri-asr"),
        ("/audio/transcribe", "nova-3"),
        ("/audio/transcribe/realtime", "flux-asr"),
    ]

    for index, (path, engine) in enumerate(candidates):
        try:
            body = await _post_json(path, payload, timeout_seconds=timeout, max_retries=0)
        except Exception:
            continue
        text = _extract_transcript_from_body(body)
        if isinstance(text, str) and text.strip():
            if index > 0:
                incr_ai_audio_fallback(endpoint="asr", stage=f"fallback_{engine}")
            return {
                "text": text.strip(),
                "lang": lang,
                "provider_status": "ok" if index == 0 else "degraded",
                "fallback_stage": "primary" if index == 0 else f"fallback_{engine}",
                "engine": engine,
            }

    incr_ai_audio_fallback(endpoint="asr", stage="all_failed")
    return {
        "text": "",
        "lang": lang,
        "provider_status": "degraded",
        "fallback_stage": "all_failed",
        "engine": "none",
    }


async def transcribe_audio(audio_url: str, lang: str = "fon") -> str:
    meta = await transcribe_audio_with_meta(audio_url=audio_url, lang=lang)
    return str(meta.get("text") or "")


async def synthesize_speech_with_meta(text: str, lang: str = "fon") -> dict:
    """
    TTS with graceful fallback. Never raises provider errors.
    Returns normalized metadata for frontend behavior.
    
    Enhanced v1: Redis cache for audio URLs (7d standard, 1d dynamic).
    """
    start_time = time.monotonic()
    lang = _normalize_tts_lang(lang)
    raw_input_text = str(text or "").strip()
    prepared = await _prepare_tts_text(raw_input_text, lang)
    input_text = prepared["tts_text"]
    
    if not input_text:
        return {
            "audio_url": _silence_wav_data_uri(),
            "lang": lang,
            "provider_status": "not_used",
            "fallback_stage": "empty_input",
            "engine": "none",
            "audio_kind": "data_uri",
            "cache_hit": False,
        }

    # NEW: Check cache first
    try:
        from app.services.tts_cache_service import get_cached_tts, cache_tts_result
        
        cached = await get_cached_tts(input_text, lang)
        if cached:
            duration = time.monotonic() - start_time
            observe_tts_synthesis_latency(
                lang=lang,
                engine=cached.get("engine", "cached"),
                cache_hit=True,
                duration_s=duration
            )
            logger.debug(f"[TTS] Cache HIT for: {input_text[:30]}...")
            return cached
    except Exception as exc:
        logger.warning(f"[TTS] Cache check failed: {exc}")

    timeout = max(5.0, float(settings.AI_HTTP_TIMEOUT_SECONDS))

    # Helper to cache and return result
    async def _cache_and_return(result: dict) -> dict:
        """Cache successful result and add metrics."""
        duration = time.monotonic() - start_time
        result["cache_hit"] = False
        
        # Record latency metric
        observe_tts_synthesis_latency(
            lang=lang,
            engine=result.get("engine", "unknown"),
            cache_hit=False,
            duration_s=duration
        )
        
        # Cache if remote URL (not data URI)
        if result.get("audio_kind") == "remote_url":
            try:
                await cache_tts_result(input_text, lang, result)
                logger.debug(f"[TTS] Cached result for: {input_text[:30]}...")
            except Exception as exc:
                logger.warning(f"[TTS] Cache save failed: {exc}")
        
        return result

    # Use afri-voice-tts ONLY for Fon language
    # For FR/EN, skip to fallback (gpt-audio-1.5) which supports those languages
    if lang == "fon":
        try:
            body = await _post_json(
                "/audio/afri-voice/tts",
                {"text": input_text, "language": lang, "lang": lang},
                timeout_seconds=timeout,
            )
            url = _extract_tts_audio_url(body)
            if url:
                result = {
                    "audio_url": url,
                    "lang": lang,
                    "tts_text": input_text,
                    "source_text": raw_input_text,
                    "text_prep_status": prepared["provider_status"],
                    "provider_status": "ok",
                    "fallback_stage": "primary",
                    "engine": "afri-voice-tts",
                    "audio_kind": "remote_url",
                }
                return await _cache_and_return(result)
        except Exception as exc:
            logger.warning("TTS afri-voice provider failed: %s", exc)
            incr_ai_audio_fallback(endpoint="tts", stage="afri_voice_failed")

    try:
        audio_bytes = await _post_bytes(
            "/audio/speech",
            {
                "input": input_text,
                "voice": "nova",
                "response_format": "mp3",
            },
            timeout_seconds=timeout,
        )
        encoded = base64.b64encode(audio_bytes).decode("ascii")
        incr_ai_audio_fallback(endpoint="tts", stage="fallback_audio_speech")
        result = {
                "audio_url": f"data:audio/mp3;base64,{encoded}",
                "lang": lang,
                "tts_text": input_text,
                "source_text": raw_input_text,
                "text_prep_status": prepared["provider_status"],
                "provider_status": "degraded",
            "fallback_stage": "fallback_audio_speech",
            "engine": "gpt-audio-1.5",
            "audio_kind": "data_uri",
        }
        return await _cache_and_return(result)
    except Exception as exc:
        logger.warning("TTS audio/speech fallback failed: %s", exc)
        incr_ai_audio_fallback(endpoint="tts", stage="audio_speech_failed")

    try:
        body = await _post_json(
            "/audio/chat/completions",
            {
                "messages": [{"role": "user", "content": input_text[:1000]}],
                "voice": "alloy",
            },
            timeout_seconds=timeout,
        )
        audio_b64 = (((body.get("choices") or [{}])[0].get("message") or {}).get("audio") or {}).get("data")
        if isinstance(audio_b64, str) and audio_b64.strip():
            incr_ai_audio_fallback(endpoint="tts", stage="fallback_audio_chat")
            result = {
                "audio_url": f"data:audio/mp3;base64,{audio_b64.strip()}",
                "lang": lang,
                "tts_text": input_text,
                "source_text": raw_input_text,
                "text_prep_status": prepared["provider_status"],
                "provider_status": "degraded",
                "fallback_stage": "fallback_audio_chat",
                "engine": "audio-chat-completions",
                "audio_kind": "data_uri",
            }
            return await _cache_and_return(result)
    except Exception as exc:
        logger.warning("TTS audio/chat fallback failed: %s", exc)
        incr_ai_audio_fallback(endpoint="tts", stage="audio_chat_failed")

    incr_ai_audio_fallback(endpoint="tts", stage="fallback_local_silence")
    result = {
        "audio_url": _silence_wav_data_uri(),
        "lang": lang,
        "tts_text": input_text,
        "source_text": raw_input_text,
        "text_prep_status": prepared["provider_status"],
        "provider_status": "degraded",
        "fallback_stage": "fallback_local_silence",
        "engine": "local",
        "audio_kind": "data_uri",
        "cache_hit": False,
    }
    return result


async def synthesize_speech(text: str, lang: str = "fon") -> str:
    meta = await synthesize_speech_with_meta(text=text, lang=lang)
    return str(meta.get("audio_url") or _silence_wav_data_uri())


async def analyze_photo_vision(media_url: str, note: str | None = None) -> dict:
    """
    Analyse une photo via le modèle vision pour extraire des données structurées de l'incident.
    Retourne un dict avec road_surface, obstacle_type, water_presence, danger_level, suggested_category.
    """
    _FALLBACK = {
        "road_surface": None,
        "obstacle_type": None,
        "water_presence": False,
        "danger_level": 0,
        "suggested_category": "incident",
        "confidence": 0.0,
        "provider_status": "degraded",
    }

    url = str(media_url or "").strip()
    if not url:
        return {**_FALLBACK, "provider_status": "not_used"}

    system_prompt = (
        "Tu es un expert en analyse d'images de terrain africain. "
        "Analyse cette image et retourne un JSON avec exactement ces clés: "
        'road_surface ("goudron"|"laterite"|"piste"|"impraticable"), '
        "obstacle_type (string ou null), water_presence (bool), "
        "danger_level (entier 1-5), suggested_category (string), confidence (float 0-1)."
    )
    user_content = [{"type": "image_url", "image_url": {"url": url}}]
    if note:
        user_content.insert(0, {"type": "text", "text": f"Note: {note.strip()[:200]}"})

    payload = {
        "model": settings.AI_VISION_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "max_tokens": 200,
    }

    try:
        result = await _post_json("/chat/completions", payload)
        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = json.loads(content.strip())
        return {
            "road_surface": parsed.get("road_surface"),
            "obstacle_type": parsed.get("obstacle_type"),
            "water_presence": bool(parsed.get("water_presence", False)),
            "danger_level": max(0, min(5, int(parsed.get("danger_level") or 0))),
            "suggested_category": str(parsed.get("suggested_category") or "incident"),
            "confidence": max(0.0, min(1.0, float(parsed.get("confidence") or 0.0))),
            "provider_status": "ok",
        }
    except Exception:
        return _FALLBACK


async def run_enrichment(
    job_id: str,
    contribution_id: uuid.UUID,
    text: str,
    tasks: list[AiTask],
    db: AsyncSession,
) -> None:
    results: dict[str, dict] = {}
    errors: dict[str, str] = {}

    for task in tasks:
        try:
            results[task] = await _call_llm(text, task)
        except Exception as exc:
            errors[task] = str(exc)

    confidences = [v.get("confidence", 0.8) for v in results.values() if isinstance(v, dict)]
    avg_confidence = sum(confidences) / len(confidences) if confidences else None

    from sqlalchemy import select
    enrichment = (
        await db.execute(select(AiEnrichment).where(AiEnrichment.job_id == job_id))
    ).scalar_one_or_none()

    if enrichment:
        enrichment.results = {**results, "_errors": errors}
        enrichment.confidence = avg_confidence
        enrichment.status = "completed" if not errors else "partial"
        enrichment.completed_at = datetime.now(timezone.utc)

        from app.models.contribution import Contribution, ContributionStatus
        from app.services.alerts_service import create_alert_for_contribution

        contribution = await db.get(Contribution, contribution_id)
        if contribution is not None:
            await create_alert_for_contribution(
                db,
                contribution,
                source="ai.enrichment.completed",
                payload={
                    "job_id": job_id,
                    "status": enrichment.status,
                    "confidence": avg_confidence,
                },
                severity="info",
            )
        await db.commit()

        # Auto-promotion si scores suffisamment bons
        if contribution is not None:
            await db.refresh(contribution)
            spam = contribution.spam_risk
            policy = contribution.policy_score
            quality = contribution.quality_score
            if (
                spam is not None and float(spam) < 0.2
                and policy is not None and float(policy) > 0.7
                and quality is not None and float(quality) > 0.6
                and contribution.status not in {ContributionStatus.published, ContributionStatus.rejected}
            ):
                from app.models.events import AuditLog  # noqa: PLC0415
                contribution.status = ContributionStatus.published
                contribution.published_at = datetime.now(timezone.utc)
                db.add(AuditLog(
                    id=uuid.uuid4(),
                    actor_id=None,
                    action="contribution.auto_promoted",
                    resource_type="contribution",
                    resource_id=str(contribution.id),
                    payload={"spam_risk": spam, "policy_score": policy, "quality_score": quality},
                    request_id=None,
                ))
                await db.commit()
