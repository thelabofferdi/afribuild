from __future__ import annotations

import json
import hashlib
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError

from app.core.config import settings


DEFAULT_MODEL_VERSION = "heuristic_v0"
DEFAULT_MODEL_NAME = "eta_heuristic"
ONLINE_METRICS_KEY = "predict:traffic:online:v1"
ONLINE_ERRORS_KEY = "predict:traffic:online:v1:abs_errors"


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _safe_float(value: Any, default: float | None = None) -> float | None:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _mean(values: list[float], default: float) -> float:
    if not values:
        return default
    return sum(values) / len(values)


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = _clip(p, 0.0, 1.0) * (len(sorted_values) - 1)
    lower = int(rank)
    upper = min(len(sorted_values) - 1, lower + 1)
    weight = rank - lower
    return (sorted_values[lower] * (1.0 - weight)) + (sorted_values[upper] * weight)


def _bucket_incident(incident_count: int | None) -> str:
    count = max(0, int(incident_count or 0))
    if count <= 0:
        return "0"
    if count == 1:
        return "1"
    return "2_plus"


def _bucket_rain(precipitation_mm: float | None) -> str:
    rain = max(0.0, float(precipitation_mm or 0.0))
    if rain <= 0.1:
        return "none"
    if rain <= 2.0:
        return "light"
    return "heavy"


def _coerce_multiplier_table(values: Any) -> dict[str, float]:
    if not isinstance(values, dict):
        return {}
    out: dict[str, float] = {}
    for key, value in values.items():
        parsed = _safe_float(value)
        if parsed is None:
            continue
        out[str(key)] = _clip(float(parsed), 0.5, 2.0)
    return out


def _resolve_canary_key(
    *,
    user_id: str | None,
    header_value: str | None,
    request_fingerprint: str | None,
    allow_anonymous: bool,
) -> tuple[str | None, str]:
    user_key = str(user_id or "").strip()
    if user_key:
        return user_key, "user_id"

    header_key = str(header_value or "").strip()
    if header_key:
        return header_key, "header"

    if allow_anonymous:
        fingerprint_key = str(request_fingerprint or "").strip()
        if fingerprint_key:
            return fingerprint_key, "request_fingerprint"

    return None, "none"


def _canary_bucket(*, salt: str, key: str) -> int:
    digest = hashlib.sha256(f"{salt}:{key}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=False) % 10000


def resolve_canary_assignment(
    *,
    user_id: str | None,
    header_value: str | None,
    request_fingerprint: str | None,
) -> dict[str, Any]:
    rollout_percent = _clip(_safe_float(settings.TRAFFIC_MODEL_CANARY_PERCENT, 0.0) or 0.0, 0.0, 100.0)
    threshold = max(0, min(10000, int(rollout_percent * 100)))
    salt = str(settings.TRAFFIC_MODEL_CANARY_SALT or "").strip()

    key, key_source = _resolve_canary_key(
        user_id=user_id,
        header_value=header_value,
        request_fingerprint=request_fingerprint,
        allow_anonymous=bool(settings.TRAFFIC_MODEL_CANARY_ALLOW_ANONYMOUS),
    )

    enabled = bool(settings.TRAFFIC_MODEL_CANARY_ENABLED) and bool(salt) and threshold > 0 and key is not None
    if not enabled:
        return {
            "enabled": False,
            "selected": False,
            "bucket": None,
            "threshold": threshold,
            "key_source": key_source,
        }

    bucket = _canary_bucket(salt=salt, key=key)
    return {
        "enabled": True,
        "selected": bucket < threshold,
        "bucket": bucket,
        "threshold": threshold,
        "key_source": key_source,
    }


def _load_artifact(path: str | None = None) -> dict[str, Any] | None:
    artifact_path = Path(path or settings.TRAFFIC_MODEL_ARTIFACT_PATH)
    if not artifact_path.exists() or not artifact_path.is_file():
        return None

    try:
        raw = json.loads(artifact_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(raw, dict):
        return None

    required = {
        "model_name",
        "model_version",
        "global_multiplier",
    }
    if not required.issubset(raw.keys()):
        return None

    return raw


def get_eta_model_meta() -> dict[str, Any]:
    canary_meta = {
        "enabled": bool(settings.TRAFFIC_MODEL_CANARY_ENABLED),
        "rollout_percent": round(
            _clip(_safe_float(settings.TRAFFIC_MODEL_CANARY_PERCENT, 0.0) or 0.0, 0.0, 100.0),
            4,
        ),
        "hash_header": str(settings.TRAFFIC_MODEL_CANARY_HASH_HEADER or "X-Canary-Key"),
        "allow_anonymous": bool(settings.TRAFFIC_MODEL_CANARY_ALLOW_ANONYMOUS),
        "salt_configured": bool(str(settings.TRAFFIC_MODEL_CANARY_SALT or "").strip()),
    }

    artifact = _load_artifact()
    if artifact is None:
        return {
            "enabled": bool(settings.TRAFFIC_MODEL_ENABLED),
            "shadow_mode": bool(settings.TRAFFIC_MODEL_SHADOW_MODE),
            "model_name": DEFAULT_MODEL_NAME,
            "model_version": DEFAULT_MODEL_VERSION,
            "artifact_path": settings.TRAFFIC_MODEL_ARTIFACT_PATH,
            "artifact_status": "missing",
            "trained_at": None,
            "metrics": None,
            "canary": canary_meta,
        }

    return {
        "enabled": bool(settings.TRAFFIC_MODEL_ENABLED),
        "shadow_mode": bool(settings.TRAFFIC_MODEL_SHADOW_MODE),
        "model_name": str(artifact.get("model_name") or DEFAULT_MODEL_NAME),
        "model_version": str(artifact.get("model_version") or DEFAULT_MODEL_VERSION),
        "schema_version": str(artifact.get("schema_version") or "eta_model_v1"),
        "artifact_path": settings.TRAFFIC_MODEL_ARTIFACT_PATH,
        "artifact_status": "ready",
        "trained_at": artifact.get("trained_at"),
        "metrics": artifact.get("metrics"),
        "canary": canary_meta,
    }


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


async def record_predict_online_metrics(
    *,
    fallback_used: bool,
    feature_coverage: float,
    error_proxy_sec: float,
) -> None:
    ttl = max(60, int(settings.TRAFFIC_MODEL_ONLINE_METRICS_TTL_SECONDS))
    error_value = max(0.0, float(error_proxy_sec))
    coverage_value = _clip(float(feature_coverage), 0.0, 1.0)

    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.hincrby(ONLINE_METRICS_KEY, "count_total", 1)
        await client.hincrbyfloat(ONLINE_METRICS_KEY, "coverage_sum", coverage_value)
        if fallback_used:
            await client.hincrby(ONLINE_METRICS_KEY, "count_fallback", 1)
        await client.lpush(ONLINE_ERRORS_KEY, f"{error_value:.6f}")
        await client.ltrim(ONLINE_ERRORS_KEY, 0, 499)
        await client.expire(ONLINE_METRICS_KEY, ttl)
        await client.expire(ONLINE_ERRORS_KEY, ttl)
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()


async def get_predict_online_metrics() -> dict[str, float]:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw_meta = await client.hgetall(ONLINE_METRICS_KEY)
        raw_errors = await client.lrange(ONLINE_ERRORS_KEY, 0, 499)
    except RedisError:
        return {
            "mae_proxy": 0.0,
            "error_p95_proxy": 0.0,
            "feature_coverage": 0.0,
            "fallback_rate": 0.0,
            "samples": 0.0,
        }
    finally:
        with suppress(Exception):
            await client.aclose()

    count_total = max(0, _to_int(raw_meta.get("count_total"), 0))
    count_fallback = max(0, _to_int(raw_meta.get("count_fallback"), 0))
    coverage_sum = max(0.0, _to_float(raw_meta.get("coverage_sum"), 0.0))

    errors = [_to_float(item, 0.0) for item in raw_errors]
    errors = [value for value in errors if value >= 0.0]
    mae_proxy = (sum(errors) / len(errors)) if errors else 0.0
    error_p95_proxy = _percentile(errors, 0.95) if errors else 0.0

    if count_total > 0:
        feature_coverage = _clip(coverage_sum / count_total, 0.0, 1.0)
        fallback_rate = _clip(count_fallback / count_total, 0.0, 1.0)
    else:
        feature_coverage = 0.0
        fallback_rate = 0.0

    return {
        "mae_proxy": round(float(mae_proxy), 4),
        "error_p95_proxy": round(float(error_p95_proxy), 4),
        "feature_coverage": round(float(feature_coverage), 4),
        "fallback_rate": round(float(fallback_rate), 4),
        "samples": float(count_total),
    }


async def get_eta_model_meta_with_online() -> dict[str, Any]:
    payload = get_eta_model_meta()
    online_metrics = await get_predict_online_metrics()

    metrics_payload = payload.get("metrics")
    if not isinstance(metrics_payload, dict):
        metrics_payload = {}
    metrics_payload["online"] = online_metrics
    payload["metrics"] = metrics_payload
    return payload


def _predict_with_artifact(
    artifact: dict[str, Any],
    *,
    heuristic_duration_sec: float,
    heuristic_confidence_score: float,
    hour: int,
    weekday: int,
    is_weekend: bool,
    mode: str,
    incident_count: int | None,
    precipitation_mm: float | None,
    alternatives_count: int,
    provider_fallback_in_use: bool,
) -> dict[str, Any]:
    limits = artifact.get("limits") if isinstance(artifact.get("limits"), dict) else {}
    min_multiplier = _safe_float(limits.get("min_multiplier"), 0.65) or 0.65
    max_multiplier = _safe_float(limits.get("max_multiplier"), 1.75) or 1.75
    min_multiplier = _clip(min_multiplier, 0.5, 1.2)
    max_multiplier = _clip(max_multiplier, min_multiplier, 3.0)

    global_multiplier = _safe_float(artifact.get("global_multiplier"), 1.0) or 1.0
    hour_table = _coerce_multiplier_table(artifact.get("hour_multipliers"))
    weekday_table = _coerce_multiplier_table(artifact.get("weekday_multipliers"))
    weekend_table = _coerce_multiplier_table(artifact.get("weekend_multipliers"))
    mode_table = _coerce_multiplier_table(artifact.get("mode_multipliers"))
    incident_table = _coerce_multiplier_table(artifact.get("incident_bucket_multipliers"))
    rain_table = _coerce_multiplier_table(artifact.get("rain_bucket_multipliers"))
    fallback_table = _coerce_multiplier_table(artifact.get("provider_fallback_multipliers"))
    alternatives_table = _coerce_multiplier_table(artifact.get("alternatives_count_multipliers"))

    hour_key = str(max(0, min(23, int(hour))))
    weekday_key = str(max(0, min(6, int(weekday))))
    weekend_key = "1" if is_weekend else "0"
    mode_key = str(mode or "voiture")
    incident_key = _bucket_incident(incident_count)
    rain_key = _bucket_rain(precipitation_mm)
    alternatives_key = str(max(1, min(3, int(alternatives_count))))
    provider_key = "1" if provider_fallback_in_use else "0"

    hour_multiplier = hour_table.get(hour_key, 1.0)
    weekday_multiplier = weekday_table.get(weekday_key, 1.0)
    weekend_multiplier = weekend_table.get(weekend_key, 1.0)
    mode_multiplier = mode_table.get(mode_key, 1.0)
    incident_multiplier = incident_table.get(incident_key, 1.0)
    rain_multiplier = rain_table.get(rain_key, 1.0)
    fallback_multiplier = fallback_table.get(provider_key, 1.0)
    alternatives_multiplier = alternatives_table.get(alternatives_key, 1.0)

    model_multiplier = (
        global_multiplier
        * hour_multiplier
        * weekday_multiplier
        * weekend_multiplier
        * mode_multiplier
        * incident_multiplier
        * rain_multiplier
        * fallback_multiplier
        * alternatives_multiplier
    )
    model_multiplier = _clip(model_multiplier, min_multiplier, max_multiplier)

    predicted = max(1.0, float(heuristic_duration_sec) * model_multiplier)

    confidence_base = _safe_float(artifact.get("confidence_base"), 0.7) or 0.7
    coverage_points = 0
    coverage_points += 1 if hour_key in hour_table else 0
    coverage_points += 1 if weekday_key in weekday_table else 0
    coverage_points += 1 if mode_key in mode_table else 0
    coverage_points += 1 if incident_key in incident_table else 0
    coverage_points += 1 if rain_key in rain_table else 0

    confidence = confidence_base + (0.02 * coverage_points)
    if provider_fallback_in_use:
        confidence -= 0.07
    confidence = _clip(
        confidence,
        max(0.2, float(settings.TRAFFIC_MODEL_MIN_CONFIDENCE)),
        0.97,
    )

    return {
        "predicted_travel_time_sec": round(predicted, 2),
        "confidence_score": round(
            max(float(heuristic_confidence_score) - 0.03, confidence),
            3,
        ),
        "model_version": str(artifact.get("model_version") or DEFAULT_MODEL_VERSION),
        "fallback_used": False,
        "factors": {
            "model_multiplier": round(model_multiplier, 4),
            "hour_multiplier": round(hour_multiplier, 4),
            "weekday_multiplier": round(weekday_multiplier, 4),
            "weekend_multiplier": round(weekend_multiplier, 4),
            "mode_multiplier": round(mode_multiplier, 4),
            "incident_multiplier": round(incident_multiplier, 4),
            "rain_multiplier": round(rain_multiplier, 4),
            "fallback_multiplier": round(fallback_multiplier, 4),
            "alternatives_multiplier": round(alternatives_multiplier, 4),
            "artifact_model_name": str(artifact.get("model_name") or DEFAULT_MODEL_NAME),
        },
    }


def predict_eta_duration(
    *,
    heuristic_duration_sec: float,
    heuristic_confidence_score: float,
    hour: int,
    weekday: int,
    mode: str,
    incident_count: int | None,
    precipitation_mm: float | None,
    alternatives_count: int,
    provider_fallback_in_use: bool,
) -> dict[str, Any]:
    baseline = {
        "predicted_travel_time_sec": round(max(1.0, float(heuristic_duration_sec)), 2),
        "confidence_score": round(_clip(float(heuristic_confidence_score), 0.2, 0.99), 3),
        "model_version": DEFAULT_MODEL_VERSION,
        "fallback_used": True,
        "factors": {
            "fallback_reason": "model_disabled_or_unavailable",
        },
    }

    if not settings.TRAFFIC_MODEL_ENABLED:
        baseline["factors"]["fallback_reason"] = "model_disabled"
        return baseline

    artifact = _load_artifact()
    if artifact is None:
        baseline["factors"]["fallback_reason"] = "artifact_missing_or_invalid"
        return baseline

    try:
        return _predict_with_artifact(
            artifact,
            heuristic_duration_sec=heuristic_duration_sec,
            heuristic_confidence_score=heuristic_confidence_score,
            hour=hour,
            weekday=weekday,
            is_weekend=weekday >= 5,
            mode=mode,
            incident_count=incident_count,
            precipitation_mm=precipitation_mm,
            alternatives_count=alternatives_count,
            provider_fallback_in_use=provider_fallback_in_use,
        )
    except Exception:
        baseline["factors"]["fallback_reason"] = "artifact_runtime_failure"
        return baseline


def _baseline_duration_from_dataset_row(row: dict[str, Any]) -> float:
    distance_m = max(1.0, _safe_float(row.get("distance_m"), 1000.0) or 1000.0)
    speed_kph = _safe_float(row.get("historical_avg_speed_kph"), None)
    if speed_kph is None or speed_kph <= 0:
        speed_kph = _safe_float(row.get("avg_speed_kph"), 0.0) or 0.0
    if speed_kph <= 0:
        return max(1.0, _safe_float(row.get("travel_time_sec"), 1.0) or 1.0)
    speed_mps = speed_kph * (1000.0 / 3600.0)
    return max(1.0, distance_m / speed_mps)


def build_eta_model_artifact(
    training_rows: list[dict[str, Any]],
    *,
    model_version: str | None = None,
    holdout_rows: int = 0,
) -> dict[str, Any]:
    ratios: list[float] = []
    by_hour: dict[str, list[float]] = {}
    by_weekday: dict[str, list[float]] = {}
    by_weekend: dict[str, list[float]] = {}
    by_mode: dict[str, list[float]] = {}
    by_incident: dict[str, list[float]] = {}
    by_rain: dict[str, list[float]] = {}

    for row in training_rows:
        target = _safe_float(row.get("travel_time_sec"), None)
        if target is None or target <= 0:
            continue
        baseline = _baseline_duration_from_dataset_row(row)
        ratio = _clip(float(target) / baseline, 0.4, 2.2)
        ratios.append(ratio)

        hour_key = str(max(0, min(23, _safe_int(row.get("hour_of_day"), 0))))
        weekday_key = str(max(0, min(6, _safe_int(row.get("day_of_week"), 0))))
        weekend_key = "1" if bool(row.get("is_weekend", False)) else "0"
        mode_key = str(row.get("mode") or "voiture")
        incident_key = _bucket_incident(_safe_int(row.get("incident_count"), 0))
        rain_key = _bucket_rain(_safe_float(row.get("precipitation_mm"), 0.0))

        by_hour.setdefault(hour_key, []).append(ratio)
        by_weekday.setdefault(weekday_key, []).append(ratio)
        by_weekend.setdefault(weekend_key, []).append(ratio)
        by_mode.setdefault(mode_key, []).append(ratio)
        by_incident.setdefault(incident_key, []).append(ratio)
        by_rain.setdefault(rain_key, []).append(ratio)

    sample_size = len(ratios)
    conservative_mode = sample_size < 200
    global_ratio = 1.0 if conservative_mode else _clip(_mean(ratios, 1.0), 0.6, 1.7)

    def _table(raw: dict[str, list[float]]) -> dict[str, float]:
        if conservative_mode:
            return {}
        out: dict[str, float] = {}
        for key, values in raw.items():
            local = _mean(values, global_ratio)
            weight = _clip(len(values) / 24.0, 0.15, 1.0)
            out[key] = round(_clip((weight * local) + ((1.0 - weight) * global_ratio), 0.65, 1.75), 4)
        return out

    provider_fallback_multipliers = {
        "0": 1.0,
        "1": 1.03,
    }
    alternatives_count_multipliers = {
        "1": 1.0,
        "2": 0.99,
        "3": 0.985,
    }

    confidence_base = (
        0.56
        if conservative_mode
        else round(_clip(0.56 + (min(sample_size, 4000) / 4000.0) * 0.22, 0.56, 0.78), 3)
    )

    artifact_version = model_version or f"eta_v1_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    return {
        "schema_version": "eta_model_v1",
        "model_name": "eta_tabular_ratio_v1",
        "model_version": artifact_version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "global_multiplier": round(global_ratio, 4),
        "hour_multipliers": _table(by_hour),
        "weekday_multipliers": _table(by_weekday),
        "weekend_multipliers": _table(by_weekend),
        "mode_multipliers": _table(by_mode),
        "incident_bucket_multipliers": _table(by_incident),
        "rain_bucket_multipliers": _table(by_rain),
        "provider_fallback_multipliers": provider_fallback_multipliers,
        "alternatives_count_multipliers": alternatives_count_multipliers,
        "limits": {
            "min_multiplier": 0.65,
            "max_multiplier": 1.75,
        },
        "confidence_base": confidence_base,
        "training_stats": {
            "train_rows": len(training_rows),
            "holdout_rows": int(max(0, holdout_rows)),
            "ratio_sample_size": sample_size,
            "conservative_mode": conservative_mode,
        },
    }


def _regression_metrics(actual: list[float], predicted: list[float]) -> dict[str, float]:
    if not actual or len(actual) != len(predicted):
        return {
            "mae": 0.0,
            "mape": 0.0,
            "error_p50_sec": 0.0,
            "error_p95_sec": 0.0,
        }

    errors = [abs(a - p) for a, p in zip(actual, predicted)]
    pct_errors = [abs(a - p) / max(a, 1.0) for a, p in zip(actual, predicted)]
    return {
        "mae": round(sum(errors) / len(errors), 4),
        "mape": round(sum(pct_errors) / len(pct_errors), 6),
        "error_p50_sec": round(_percentile(errors, 0.50), 4),
        "error_p95_sec": round(_percentile(errors, 0.95), 4),
    }


def evaluate_eta_model(artifact: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    actual: list[float] = []
    baseline_predictions: list[float] = []
    model_predictions: list[float] = []

    for row in rows:
        target = _safe_float(row.get("travel_time_sec"), None)
        if target is None or target <= 0:
            continue

        baseline = _baseline_duration_from_dataset_row(row)
        model_out = _predict_with_artifact(
            artifact,
            heuristic_duration_sec=baseline,
            heuristic_confidence_score=0.7,
            hour=max(0, min(23, _safe_int(row.get("hour_of_day"), 0))),
            weekday=max(0, min(6, _safe_int(row.get("day_of_week"), 0))),
            is_weekend=bool(row.get("is_weekend", False)),
            mode=str(row.get("mode") or "voiture"),
            incident_count=_safe_int(row.get("incident_count"), 0),
            precipitation_mm=_safe_float(row.get("precipitation_mm"), 0.0),
            alternatives_count=1,
            provider_fallback_in_use=False,
        )

        actual.append(float(target))
        baseline_predictions.append(float(baseline))
        model_predictions.append(float(model_out["predicted_travel_time_sec"]))

    baseline_metrics = _regression_metrics(actual, baseline_predictions)
    model_metrics = _regression_metrics(actual, model_predictions)

    baseline_mape = baseline_metrics["mape"]
    model_mape = model_metrics["mape"]
    relative_gain_mape = 0.0
    if baseline_mape > 0:
        relative_gain_mape = (baseline_mape - model_mape) / baseline_mape

    return {
        "samples": len(actual),
        "baseline": baseline_metrics,
        "model": model_metrics,
        "relative_gain_mape": round(relative_gain_mape, 6),
    }
