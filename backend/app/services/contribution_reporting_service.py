from __future__ import annotations

from app.schemas.contribution import GeoHint, ReportSuggestedFields


def normalize_category(value: str | None) -> str:
    raw = (value or "other").strip().lower()
    return raw[:100] if raw else "other"


def safe_float(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def build_suggested_fields(
    extracted: dict,
    *,
    fallback_summary: str,
    provider_status: str,
    extra_missing: set[str] | None = None,
) -> ReportSuggestedFields:
    inferred = extracted.get("inferred_location") or {}
    missing = {
        str(item).strip()
        for item in (extracted.get("missing_fields") or [])
        if str(item).strip()
    }
    if extra_missing:
        missing.update(extra_missing)

    confidence_raw = extracted.get("confidence")
    try:
        confidence = float(confidence_raw)
    except (TypeError, ValueError):
        confidence = 0.3 if provider_status == "degraded" else 0.5
    confidence = max(0.0, min(1.0, confidence))

    normalized_provider_status = provider_status if provider_status in {"ok", "degraded", "not_used"} else "degraded"

    inferred_lat = safe_float(inferred.get("lat"))
    inferred_lng = safe_float(inferred.get("lng"))

    raw_severity = str(extracted.get("severity") or "unknown").strip().lower()
    severity = raw_severity if raw_severity in {"low", "medium", "high", "unknown"} else "unknown"

    return ReportSuggestedFields(
        incident_type=str(extracted.get("incident_type") or extracted.get("category") or "unknown"),
        severity=severity,
        summary=str(extracted.get("summary") or fallback_summary or "Information a confirmer"),
        inferred_lat=inferred_lat,
        inferred_lng=inferred_lng,
        geo_hint=GeoHint(lat=inferred_lat, lng=inferred_lng),
        confidence_score=confidence,
        confidence=confidence,
        missing_fields=sorted(missing),
        provider_status=normalized_provider_status,
    )
