#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.traffic import EtaModelRegistryV1, TrafficTrainingDatasetV1, TrafficTrainingDatasetV2
from app.services.traffic_model_service import build_eta_model_artifact, evaluate_eta_model


def _to_row_v1(item: TrafficTrainingDatasetV1) -> dict[str, Any]:
    return {
        "segment_key": item.segment_key,
        "bucket_start": item.bucket_start.isoformat() if item.bucket_start else None,
        "mode": item.mode,
        "travel_time_sec": float(item.travel_time_sec),
        "distance_m": float(item.distance_m),
        "avg_speed_kph": float(item.avg_speed_kph),
        "historical_avg_speed_kph": (
            float(item.historical_avg_speed_kph)
            if item.historical_avg_speed_kph is not None
            else None
        ),
        "incident_count": int(item.incident_count),
        "precipitation_mm": (
            float(item.precipitation_mm) if item.precipitation_mm is not None else None
        ),
        "hour_of_day": int(item.hour_of_day),
        "day_of_week": int(item.day_of_week),
        "is_weekend": bool(item.is_weekend),
        "feature_version": item.feature_version,
    }


def _to_row_v2(item: TrafficTrainingDatasetV2) -> dict[str, Any]:
    return {
        "segment_key": item.segment_key,
        "bucket_start": item.bucket_start.isoformat() if item.bucket_start else None,
        "mode": item.mode,
        "travel_time_sec": float(item.travel_time_sec),
        "distance_m": float(item.distance_m),
        "avg_speed_kph": float(item.avg_speed_kph),
        "historical_avg_speed_kph": None,
        "incident_count": int(item.incident_count_nearby),
        "precipitation_mm": (
            float(item.precipitation_mm) if item.precipitation_mm is not None else None
        ),
        "hour_of_day": int(item.hour_of_day),
        "day_of_week": int(item.day_of_week),
        "is_weekend": bool(item.is_weekend),
        "feature_version": item.feature_version,
    }


async def _load_dataset_rows(feature_version: str) -> list[dict[str, Any]]:
    async with AsyncSessionLocal() as db:
        normalized = str(feature_version).strip().lower()
        if normalized.startswith("v2"):
            effective_feature_version = "v2"
            stmt = (
                select(TrafficTrainingDatasetV2)
                .where(TrafficTrainingDatasetV2.feature_version == effective_feature_version)
                .order_by(TrafficTrainingDatasetV2.bucket_start.asc())
            )
            rows = (await db.execute(stmt)).scalars().all()
            return [_to_row_v2(item) for item in rows]

        effective_feature_version = "v1" if normalized == "v1" else feature_version
        stmt = (
            select(TrafficTrainingDatasetV1)
            .where(TrafficTrainingDatasetV1.feature_version == effective_feature_version)
            .order_by(TrafficTrainingDatasetV1.bucket_start.asc())
        )
        rows = (await db.execute(stmt)).scalars().all()
        return [_to_row_v1(item) for item in rows]


async def _register_eta_model(
    *,
    args: argparse.Namespace,
    model_version: str,
    artifact_path: Path,
    metrics_out: Path,
) -> None:
    model_version = str(model_version or "").strip()
    if not model_version:
        raise RuntimeError("model_version is required to register ETA model")

    now_utc = datetime.now(timezone.utc)
    values = {
        "model_version": model_version,
        "status": "staging",
        "artifact_path": str(artifact_path),
        "metrics_path": str(metrics_out),
        "feature_version": str(args.feature_version),
        "run_id": str(args.run_id) if args.run_id else None,
        "notes": str(getattr(args, "notes", "") or "").strip() or None,
        "created_at": now_utc,
    }

    async with AsyncSessionLocal() as db:
        stmt = pg_insert(EtaModelRegistryV1).values(values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_eta_model_registry_v1_model_version",
            set_={
                "status": stmt.excluded.status,
                "artifact_path": stmt.excluded.artifact_path,
                "metrics_path": stmt.excluded.metrics_path,
                "feature_version": stmt.excluded.feature_version,
                "run_id": stmt.excluded.run_id,
                "notes": stmt.excluded.notes,
                "created_at": stmt.excluded.created_at,
            },
        )
        await db.execute(stmt)
        await db.commit()


def _split_train_holdout(rows: list[dict], holdout_ratio: float) -> tuple[list[dict], list[dict]]:
    if not rows:
        return [], []
    ratio = max(0.05, min(0.5, float(holdout_ratio)))
    holdout_count = max(1, int(len(rows) * ratio))
    if holdout_count >= len(rows):
        holdout_count = 1
    train = rows[:-holdout_count]
    holdout = rows[-holdout_count:]
    if not train:
        train = rows
        holdout = rows[-1:]
    return train, holdout


def _parse_iso_datetime(value: str) -> datetime:
    normalized = str(value).strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp_path.replace(path)


def _validate_quality_snapshot(
    *,
    snapshot_path: Path,
    max_age_hours: float,
    feature_version: str,
) -> tuple[bool, dict[str, Any]]:
    if not snapshot_path.exists() or not snapshot_path.is_file():
        return False, {
            "status": "error",
            "reason": "quality_snapshot_missing",
            "quality_snapshot": str(snapshot_path),
        }

    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, {
            "status": "error",
            "reason": "quality_snapshot_unparseable",
            "quality_snapshot": str(snapshot_path),
            "error": str(exc),
        }

    generated_at = snapshot.get("generated_at")
    if not isinstance(generated_at, str) or not generated_at.strip():
        return False, {
            "status": "error",
            "reason": "quality_snapshot_generated_at_missing",
            "quality_snapshot": str(snapshot_path),
        }

    try:
        generated_at_dt = _parse_iso_datetime(generated_at)
    except Exception as exc:
        return False, {
            "status": "error",
            "reason": "quality_snapshot_generated_at_invalid",
            "quality_snapshot": str(snapshot_path),
            "error": str(exc),
        }

    now_utc = datetime.now(timezone.utc)
    snapshot_age_hours = max(0.0, (now_utc - generated_at_dt).total_seconds() / 3600.0)
    if snapshot_age_hours > float(max_age_hours):
        return False, {
            "status": "error",
            "reason": "quality_snapshot_too_old",
            "quality_snapshot": str(snapshot_path),
            "snapshot_age_hours": round(snapshot_age_hours, 6),
            "max_snapshot_age_hours": float(max_age_hours),
            "generated_at": generated_at_dt.isoformat(),
        }

    gate_result = snapshot.get("gate_result") if isinstance(snapshot.get("gate_result"), dict) else {}
    gate_pass = gate_result.get("pass")
    if gate_pass is None:
        gate_pass = snapshot.get("pass")
    if gate_pass is not True:
        return False, {
            "status": "error",
            "reason": "quality_snapshot_gates_failed",
            "quality_snapshot": str(snapshot_path),
            "gate_pass": bool(gate_pass),
            "failures": gate_result.get("failures", []),
        }

    normalized_feature = str(feature_version).strip().lower()
    if normalized_feature.startswith("v2"):
        quality_report = (
            snapshot.get("quality_report") if isinstance(snapshot.get("quality_report"), dict) else {}
        )
        quality = quality_report.get("quality") if isinstance(quality_report.get("quality"), dict) else {}
        quality_v2 = quality.get("v2") if isinstance(quality.get("v2"), dict) else {}
        v2_rows = int(quality_v2.get("rows") or 0)
        if v2_rows <= 0:
            return False, {
                "status": "error",
                "reason": "quality_snapshot_feature_incompatible",
                "quality_snapshot": str(snapshot_path),
                "feature_version": feature_version,
                "training_dataset_v2_rows": v2_rows,
            }

    return True, {
        "quality_snapshot": str(snapshot_path),
        "snapshot_generated_at": generated_at_dt.isoformat(),
        "snapshot_age_hours": round(snapshot_age_hours, 6),
        "gate_pass": True,
    }


async def run(args: argparse.Namespace) -> int:
    if args.strict_data_quality:
        snapshot_path = Path(args.quality_snapshot).expanduser().resolve()
        valid_snapshot, snapshot_result = _validate_quality_snapshot(
            snapshot_path=snapshot_path,
            max_age_hours=args.max_snapshot_age_hours,
            feature_version=args.feature_version,
        )
        if not valid_snapshot:
            print(json.dumps(snapshot_result, indent=2, sort_keys=True))
            return 5

    dataset_rows = await _load_dataset_rows(args.feature_version)
    if len(dataset_rows) < args.min_rows:
        print(
            json.dumps(
                {
                    "status": "error",
                    "reason": "insufficient_rows",
                    "feature_version": args.feature_version,
                    "rows": len(dataset_rows),
                    "min_rows": args.min_rows,
                    "run_id": args.run_id,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 2

    train_rows, holdout_rows = _split_train_holdout(dataset_rows, args.holdout_ratio)
    artifact = build_eta_model_artifact(
        train_rows,
        model_version=args.model_version,
        holdout_rows=len(holdout_rows),
    )

    train_metrics = evaluate_eta_model(artifact, train_rows)
    holdout_metrics = evaluate_eta_model(artifact, holdout_rows)

    artifact["metrics"] = {
        "train": train_metrics,
        "holdout": holdout_metrics,
    }

    artifact_path = Path(args.artifact_path).expanduser().resolve()
    _atomic_write_json(artifact_path, artifact)

    metrics_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_name": artifact.get("model_name"),
        "model_version": artifact.get("model_version"),
        "feature_version": args.feature_version,
        "run_id": args.run_id,
        "artifact_path": str(artifact_path),
        "train": train_metrics,
        "holdout": holdout_metrics,
        "relative_gain_mape": holdout_metrics.get("relative_gain_mape", 0.0),
    }

    holdout_baseline = holdout_metrics.get("baseline") if isinstance(holdout_metrics, dict) else {}
    holdout_model = holdout_metrics.get("model") if isinstance(holdout_metrics, dict) else {}

    baseline_mae = float(holdout_baseline.get("mae", 0.0) or 0.0)
    baseline_mape = float(holdout_baseline.get("mape", 0.0) or 0.0)
    baseline_p95 = float(holdout_baseline.get("error_p95_sec", 0.0) or 0.0)
    model_mae = float(holdout_model.get("mae", 0.0) or 0.0)
    model_mape = float(holdout_model.get("mape", 0.0) or 0.0)
    model_p95 = float(holdout_model.get("error_p95_sec", 0.0) or 0.0)

    mae_regression = (model_mae - baseline_mae) / max(baseline_mae, 1e-9)
    mape_regression = (model_mape - baseline_mape) / max(baseline_mape, 1e-9)
    p95_regression = (model_p95 - baseline_p95) / max(baseline_p95, 1e-9)
    non_regression_pass = (
        mae_regression <= args.max_mae_regression
        and mape_regression <= args.max_mape_regression
        and p95_regression <= args.max_p95_regression
    )
    metrics_payload["holdout_non_regression"] = {
        "pass": bool(non_regression_pass),
        "mae_regression": round(float(mae_regression), 6),
        "mape_regression": round(float(mape_regression), 6),
        "p95_regression": round(float(p95_regression), 6),
        "max_mae_regression": float(args.max_mae_regression),
        "max_mape_regression": float(args.max_mape_regression),
        "max_p95_regression": float(args.max_p95_regression),
    }

    metrics_out = Path(args.metrics_out).expanduser().resolve()
    _atomic_write_json(metrics_out, metrics_payload)

    print(json.dumps(metrics_payload, indent=2, sort_keys=True))

    holdout_gain = float(holdout_metrics.get("relative_gain_mape", 0.0))
    if args.strict_gain and holdout_gain < args.min_relative_gain:
        print(
            "[error] holdout relative_gain_mape below threshold "
            f"({holdout_gain:.6f} < {args.min_relative_gain:.6f})"
        )
        return 3

    if args.strict_non_regression and not non_regression_pass:
        print(
            "[error] holdout non-regression gates failed "
            f"(mae={mae_regression:.6f}, mape={mape_regression:.6f}, p95={p95_regression:.6f})"
        )
        return 4

    try:
        await _register_eta_model(
            args=args,
            model_version=str(artifact.get("model_version") or args.model_version or ""),
            artifact_path=artifact_path,
            metrics_out=metrics_out,
        )
    except Exception as exc:
        print(f"[error] failed to register eta_model_registry_v1: {exc}")
        return 6

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train/eval ETA model from training dataset v1/v2")
    parser.add_argument("--feature-version", default="v2", help="feature dataset version")
    parser.add_argument(
        "--quality-snapshot",
        default=".artifacts/data_foundations/quality_snapshot.json",
        help="data quality snapshot path produced by data foundations job",
    )
    parser.add_argument(
        "--strict-data-quality",
        action="store_true",
        help="require passing, fresh quality snapshot before training",
    )
    parser.add_argument(
        "--max-snapshot-age-hours",
        type=float,
        default=36.0,
        help="maximum accepted age of quality snapshot",
    )
    parser.add_argument("--run-id", default=None, help="optional run identifier for metrics metadata")
    parser.add_argument("--holdout-ratio", type=float, default=0.2, help="holdout ratio (0.05-0.5)")
    parser.add_argument("--min-rows", type=int, default=50, help="minimum dataset rows required")
    parser.add_argument("--model-version", default=None, help="explicit model version")
    parser.add_argument(
        "--artifact-path",
        default=settings.TRAFFIC_MODEL_ARTIFACT_PATH,
        help="eta model artifact output path",
    )
    parser.add_argument(
        "--metrics-out",
        default=".artifacts/models/eta_model_metrics.json",
        help="metrics report output path",
    )
    parser.add_argument(
        "--strict-gain",
        action="store_true",
        help="return non-zero if holdout gain is below threshold",
    )
    parser.add_argument(
        "--min-relative-gain",
        type=float,
        default=-0.01,
        help="minimum accepted holdout relative_gain_mape",
    )
    parser.add_argument(
        "--strict-non-regression",
        action="store_true",
        help="return non-zero if holdout non-regression thresholds are violated",
    )
    parser.add_argument(
        "--max-mae-regression",
        type=float,
        default=0.05,
        help="maximum tolerated holdout MAE relative regression versus baseline",
    )
    parser.add_argument(
        "--max-mape-regression",
        type=float,
        default=0.05,
        help="maximum tolerated holdout MAPE relative regression versus baseline",
    )
    parser.add_argument(
        "--max-p95-regression",
        type=float,
        default=0.10,
        help="maximum tolerated holdout p95 absolute-error relative regression versus baseline",
    )
    parser.add_argument(
        "--notes",
        default=None,
        help="optional governance note stored in eta_model_registry_v1",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
