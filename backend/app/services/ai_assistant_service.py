from __future__ import annotations

import hashlib
import math
import re
import unicodedata
import uuid
from datetime import timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.contribution import Contribution
from app.models.events import ContributionEmbeddingV1
from app.services.ai_pipeline import extract_photo_report, extract_voice_report, transcribe_audio


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return " ".join(normalized.lower().split())


def _tokenize(value: str) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9]+", _normalize_text(value)) if token]


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _build_embedding(value: str, dim: int = 64) -> list[float]:
    tokens = _tokenize(value)
    if not tokens:
        return [0.0] * dim
    vector = [0.0] * dim
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:2], byteorder="big") % dim
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vector[idx] += sign
    norm = math.sqrt(sum(item * item for item in vector)) or 1.0
    return [item / norm for item in vector]


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    score = sum(a * b for a, b in zip(left, right))
    return max(-1.0, min(1.0, float(score)))


def _draft_title_from_summary(summary: str) -> str:
    title = " ".join(summary.strip().split())
    return (title or "Signalement vocal")[:120]


def _questions_for_missing_fields(missing_fields: list[str]) -> list[str]:
    mapping = {
        "location": "Pouvez-vous confirmer l'adresse ou un point de repere precis ?",
        "severity": "Quel est le niveau de gravite (faible, moyen, eleve) ?",
        "description": "Pouvez-vous decrire rapidement ce que vous voyez ?",
        "time": "Depuis quand la situation a-t-elle commence ?",
        "category": "S'agit-il d'un incident, d'un probleme de route ou d'infrastructure ?",
    }
    output: list[str] = []
    for item in missing_fields:
        key = str(item).strip().lower()
        if key in mapping:
            output.append(mapping[key])
    if not output:
        output.append("Pouvez-vous ajouter plus de details pour fiabiliser le signalement ?")
    return output


async def voice_intake(
    *,
    audio_url: str | None,
    transcript: str | None,
    lang: str,
    category_hint: str | None,
    lat: float | None,
    lng: float | None,
) -> dict[str, Any]:
    text = (transcript or "").strip()
    used_asr = False
    asr_status = "not_used"
    if not text:
        if not audio_url:
            raise AppError(ErrorCode.VALIDATION_ERROR, "audio_url or transcript is required")
        used_asr = True
        try:
            text = (await transcribe_audio(audio_url=audio_url, lang=lang)).strip()
            asr_status = "ok"
        except Exception:
            asr_status = "degraded"
            text = ""

    extraction = await extract_voice_report(text or "Signalement vocal", category_hint)
    incident_type = str(extraction.get("incident_type") or category_hint or "transport")
    summary = str(extraction.get("summary") or text[:120] or "Signalement vocal")
    inferred_location = extraction.get("inferred_location") if isinstance(extraction.get("inferred_location"), dict) else {}
    inferred_lat = inferred_location.get("lat") if inferred_location else None
    inferred_lng = inferred_location.get("lng") if inferred_location else None
    missing_fields = extraction.get("missing_fields") if isinstance(extraction.get("missing_fields"), list) else []

    draft_lat = lat if lat is not None else (float(inferred_lat) if inferred_lat is not None else None)
    draft_lng = lng if lng is not None else (float(inferred_lng) if inferred_lng is not None else None)
    if draft_lat is None or draft_lng is None:
        if "location" not in [str(item).strip().lower() for item in missing_fields]:
            missing_fields = [*missing_fields, "location"]

    provider_status = str(extraction.get("provider_status") or "degraded")
    return {
        "transcript": text,
        "asr": {
            "used": used_asr,
            "status": asr_status,
            "lang": lang,
        },
        "draft_contribution": {
            "title": _draft_title_from_summary(summary),
            "body": text or summary,
            "category": incident_type,
            "lat": draft_lat,
            "lng": draft_lng,
        },
        "confidence_score": float(extraction.get("confidence") or 0.35),
        "provider_status": provider_status,
        "missing_fields": missing_fields,
        "next_questions": _questions_for_missing_fields(missing_fields),
    }


def detect_navigation_intent(*, utterance: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    normalized = _normalize_text(utterance)
    context = context or {}
    intent = "unknown"
    confidence = 0.35
    slots: dict[str, Any] = {}

    if any(keyword in normalized for keyword in ["partage", "share", "eta", "heure d arrivee", "heure arrivee"]):
        intent = "share_eta"
        confidence = 0.9
    elif any(keyword in normalized for keyword in ["recalcule", "reroute", "nouveau trajet", "change trajet"]):
        intent = "reroute"
        confidence = 0.88
    elif any(keyword in normalized for keyword in ["arrive", "destination atteinte", "fin trajet"]):
        intent = "arrive"
        confidence = 0.84
    elif "evite" in normalized or "avoid" in normalized:
        intent = "avoid_category"
        confidence = 0.82
        categories = []
        for keyword in ["accident", "inondation", "flood", "incident", "travaux", "embouteillage"]:
            if keyword in normalized:
                categories.append(keyword)
        slots["avoid_categories"] = categories or ["incident"]
    elif any(keyword in normalized for keyword in ["aller", "emmene", "go to", "navigue", "direction"]):
        intent = "navigate_to"
        confidence = 0.8
        destination = utterance
        for marker in ["vers", "a", "to"]:
            if marker in normalized:
                split = re.split(rf"\b{marker}\b", utterance, maxsplit=1, flags=re.IGNORECASE)
                if len(split) == 2:
                    destination = split[1].strip()
                    break
        slots["destination_text"] = destination.strip()

    return {
        "intent": intent,
        "confidence_score": confidence,
        "slots": slots,
        "context": {
            "session_id": context.get("session_id"),
            "has_position": bool(context.get("position")),
        },
        "action_payload": {
            "intent": intent,
            "slots": slots,
        },
    }


def quality_check(
    *,
    title: str | None,
    body: str | None,
    category: str | None,
    lat: float | None,
    lng: float | None,
    media_refs: list[str] | None,
) -> dict[str, Any]:
    issues: list[str] = []
    tips: list[str] = []
    score = 0.0

    title_value = str(title or "").strip()
    body_value = str(body or "").strip()
    category_value = str(category or "").strip()
    media_count = len([item for item in (media_refs or []) if str(item).strip()])

    if len(title_value) >= 8:
        score += 0.2
    else:
        issues.append("title_too_short")
        tips.append("Ajoutez un titre plus descriptif (au moins 8 caracteres).")

    if len(body_value) >= 30:
        score += 0.3
    else:
        issues.append("body_too_short")
        tips.append("Ajoutez plus de contexte: impact, accessibilite, point de repere.")

    if category_value:
        score += 0.2
    else:
        issues.append("missing_category")
        tips.append("Precisez une categorie pour faciliter le tri et la moderation.")

    if lat is not None and lng is not None:
        score += 0.2
    else:
        issues.append("missing_location")
        tips.append("Ajoutez la localisation GPS pour declencher les alertes geographiques.")

    if media_count > 0:
        score += 0.1
    else:
        tips.append("Ajoutez au moins une photo/audio pour renforcer la preuve visuelle.")

    quality = round(max(0.0, min(1.0, score)), 4)
    return {
        "quality_score": quality,
        "issues": issues,
        "improvement_tips": tips,
        "ready_for_submit": quality >= 0.65,
    }


def summarize_route(
    *,
    alternatives: list[dict[str, Any]],
    signals_on_route: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    if not alternatives:
        raise AppError(ErrorCode.VALIDATION_ERROR, "At least one route alternative is required")
    ranked = sorted(
        alternatives,
        key=lambda item: (
            -float(item.get("score", 0.0)),
            float(item.get("duration_s", 1e12)),
        ),
    )
    best = ranked[0]
    duration_s = float(best.get("duration_s") or 0.0)
    distance_m = float(best.get("distance_m") or 0.0)
    summary_short = (
        f"Itineraire recommande: {round(distance_m/1000, 2)} km en environ {round(duration_s/60, 1)} min"
        if duration_s > 0
        else f"Itineraire recommande: {round(distance_m/1000, 2)} km"
    )

    penalty_reasons = best.get("penalty_reasons") if isinstance(best.get("penalty_reasons"), list) else []
    risk_notes = [str(item) for item in penalty_reasons if str(item).strip()]
    if signals_on_route:
        risk_notes.extend([f"signal:{str(item.get('category') or 'incident')}" for item in signals_on_route[:5]])
    deduped_risk = []
    seen: set[str] = set()
    for item in risk_notes:
        if item in seen:
            continue
        seen.add(item)
        deduped_risk.append(item)

    return {
        "summary_short": summary_short,
        "best_option_reason": "highest_score_then_fastest",
        "recommended_route": best,
        "risk_notes": deduped_risk,
    }


async def translate_text(
    *,
    text: str,
    source_lang: str,
    target_lang: str,
) -> dict[str, Any]:
    source = str(source_lang or "auto").strip().lower() or "auto"
    target = str(target_lang or "fr").strip().lower() or "fr"
    content = str(text or "")
    if not content.strip():
        raise AppError(ErrorCode.VALIDATION_ERROR, "text is required")
    if source == target:
        return {
            "translated_text": content,
            "source_lang": source,
            "target_lang": target,
            "provider_status": "not_used",
        }

    if not settings.AI_API_KEY:
        return {
            "translated_text": content,
            "source_lang": source,
            "target_lang": target,
            "provider_status": "degraded",
            "note": "AI translation provider is not configured",
        }

    prompt = (
        f"Translate the following text from '{source}' to '{target}'. "
        "Return JSON only: {\"translated_text\": \"...\", \"detected_source_lang\": \"...\"}."
    )
    payload = {
        "model": settings.AI_DEFAULT_MODEL,
        "messages": [
            {"role": "system", "content": "You are a translation assistant. Reply with strict JSON only."},
            {"role": "user", "content": f"{prompt}\n\nText:\n{content[:3000]}"},
        ],
        "temperature": 0.1,
        "max_tokens": 400,
    }
    url = f"{settings.AI_API_BASE_URL.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.AI_API_KEY}",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(max(5.0, settings.AI_HTTP_TIMEOUT_SECONDS))) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
        content_json = body["choices"][0]["message"]["content"]
        import json as _json

        parsed = _json.loads(content_json)
        translated = str(parsed.get("translated_text") or content)
        detected = str(parsed.get("detected_source_lang") or source)
        return {
            "translated_text": translated,
            "source_lang": detected,
            "target_lang": target,
            "provider_status": "ok",
        }
    except Exception:
        return {
            "translated_text": content,
            "source_lang": source,
            "target_lang": target,
            "provider_status": "degraded",
            "note": "Translation fallback used",
        }


async def analyze_photo(
    *,
    media_ref: str,
    note: str | None,
    category_hint: str | None,
) -> dict[str, Any]:
    if not str(media_ref or "").strip():
        raise AppError(ErrorCode.VALIDATION_ERROR, "media_ref is required")
    extraction = await extract_photo_report(media_ref, note, category_hint)
    scene_text = f"{note or ''} {extraction.get('summary') or ''}".lower()
    objects = []
    for keyword in ["route", "car", "bus", "moto", "flood", "water", "shop", "building", "bridge", "market"]:
        if keyword in scene_text:
            objects.append(keyword)
    if not objects:
        objects = ["unknown"]
    return {
        "media_ref": media_ref,
        "scene_type": str(extraction.get("incident_type") or category_hint or "unknown"),
        "severity_hint": str(extraction.get("severity") or "unknown"),
        "summary": str(extraction.get("summary") or ""),
        "detected_objects": objects,
        "confidence": float(extraction.get("confidence") or 0.35),
        "provider_status": str(extraction.get("provider_status") or "degraded"),
    }


async def deduplicate_contribution(
    db: AsyncSession,
    *,
    contribution_id: uuid.UUID | None,
    title: str | None,
    body: str | None,
    category: str | None,
    lat: float | None,
    lng: float | None,
    threshold: float = 0.82,
) -> dict[str, Any]:
    source_contribution = None
    if contribution_id is not None:
        source_contribution = await db.get(Contribution, contribution_id)
        if source_contribution is None:
            raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")

    title_value = str(title or (source_contribution.title if source_contribution is not None else "")).strip()
    body_value = str(body or (source_contribution.body if source_contribution is not None else "")).strip()
    category_value = str(category or (source_contribution.category if source_contribution is not None else "")).strip()
    text_blob = "\n".join(item for item in [title_value, body_value, category_value] if item).strip()
    if not text_blob:
        raise AppError(ErrorCode.VALIDATION_ERROR, "title/body/category are required for deduplication")

    query_embedding = _build_embedding(text_blob)
    text_hash = _hash_text(text_blob)

    if source_contribution is not None:
        row = (
            await db.execute(
                select(ContributionEmbeddingV1).where(ContributionEmbeddingV1.contribution_id == source_contribution.id)
            )
        ).scalars().first()
        if row is None:
            row = ContributionEmbeddingV1(
                contribution_id=source_contribution.id,
                embedding_dim=len(query_embedding),
                embedding=query_embedding,
                source_text=text_blob[:2500],
                text_hash=text_hash,
            )
            db.add(row)
        else:
            row.embedding_dim = len(query_embedding)
            row.embedding = query_embedding
            row.source_text = text_blob[:2500]
            row.text_hash = text_hash
        await db.commit()

    joined_rows = (
        await db.execute(
            select(ContributionEmbeddingV1, Contribution)
            .join(Contribution, Contribution.id == ContributionEmbeddingV1.contribution_id)
            .limit(500)
        )
    ).all()

    similar_reports: list[dict[str, Any]] = []
    for embedding_row, contribution_row in joined_rows:
        if contribution_id is not None and contribution_row.id == contribution_id:
            continue
        candidate_embedding = embedding_row.embedding if isinstance(embedding_row.embedding, list) else []
        candidate_vector = [float(item) for item in candidate_embedding if isinstance(item, (int, float))]
        if len(candidate_vector) != len(query_embedding):
            continue
        score = _cosine_similarity(query_embedding, candidate_vector)
        if score < 0.45:
            continue
        similar_reports.append(
            {
                "contribution_id": str(contribution_row.id),
                "title": contribution_row.title,
                "category": contribution_row.category,
                "status": contribution_row.status.value if hasattr(contribution_row.status, "value") else str(contribution_row.status),
                "created_at": contribution_row.created_at.astimezone(timezone.utc).isoformat() if contribution_row.created_at else None,
                "score": round(score, 4),
            }
        )

    similar_reports.sort(key=lambda item: (-float(item["score"]), str(item["contribution_id"])))
    top = similar_reports[:5]
    is_duplicate = bool(top and float(top[0]["score"]) >= threshold)
    return {
        "is_duplicate": is_duplicate,
        "threshold": threshold,
        "similar_reports": top,
        "merge_suggestion": (
            "merge_with_existing" if is_duplicate else "create_new_contribution"
        ),
        "query": {
            "contribution_id": str(contribution_id) if contribution_id else None,
            "title": title_value,
            "category": category_value,
            "lat": lat,
            "lng": lng,
        },
    }
