import argparse
import asyncio
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


_TRAIN_SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "train_eta_model.py"
_TRAIN_SPEC = importlib.util.spec_from_file_location("train_eta_model_script", _TRAIN_SCRIPT_PATH)
assert _TRAIN_SPEC is not None
assert _TRAIN_SPEC.loader is not None
train_eta_model = importlib.util.module_from_spec(_TRAIN_SPEC)
_TRAIN_SPEC.loader.exec_module(train_eta_model)


def _build_args(
    *,
    quality_snapshot: Path,
    feature_version: str = "v2",
    strict_data_quality: bool = True,
    max_snapshot_age_hours: float = 36.0,
    min_rows: int = 2,
    artifact_path: Path,
    metrics_out: Path,
) -> argparse.Namespace:
    return argparse.Namespace(
        feature_version=feature_version,
        quality_snapshot=str(quality_snapshot),
        strict_data_quality=strict_data_quality,
        max_snapshot_age_hours=max_snapshot_age_hours,
        run_id="test-run",
        holdout_ratio=0.2,
        min_rows=min_rows,
        model_version="test-model-v1",
        artifact_path=str(artifact_path),
        metrics_out=str(metrics_out),
        strict_gain=False,
        min_relative_gain=-0.01,
        strict_non_regression=False,
        max_mae_regression=0.05,
        max_mape_regression=0.05,
        max_p95_regression=0.10,
    )


def _write_snapshot(
    *,
    path: Path,
    generated_at: datetime,
    gate_pass: bool,
    v2_rows: int,
) -> None:
    payload = {
        "generated_at": generated_at.isoformat(),
        "pass": gate_pass,
        "gate_result": {
            "pass": gate_pass,
            "failures": [] if gate_pass else [{"gate": "min_training_dataset_v2_rows"}],
        },
        "quality_report": {
            "quality": {
                "v2": {
                    "rows": v2_rows,
                }
            }
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_strict_data_quality_fails_when_snapshot_missing(tmp_path):
    missing_snapshot = tmp_path / "missing_quality_snapshot.json"
    args = _build_args(
        quality_snapshot=missing_snapshot,
        artifact_path=tmp_path / "artifact.json",
        metrics_out=tmp_path / "metrics.json",
    )

    code = asyncio.run(train_eta_model.run(args))

    assert code == 5


def test_strict_data_quality_fails_when_snapshot_gate_pass_false(tmp_path):
    snapshot_path = tmp_path / "quality_snapshot.json"
    _write_snapshot(
        path=snapshot_path,
        generated_at=datetime.now(timezone.utc),
        gate_pass=False,
        v2_rows=100,
    )
    args = _build_args(
        quality_snapshot=snapshot_path,
        artifact_path=tmp_path / "artifact.json",
        metrics_out=tmp_path / "metrics.json",
    )

    code = asyncio.run(train_eta_model.run(args))

    assert code == 5


def test_strict_data_quality_fails_when_snapshot_is_stale(tmp_path):
    snapshot_path = tmp_path / "quality_snapshot.json"
    _write_snapshot(
        path=snapshot_path,
        generated_at=datetime.now(timezone.utc) - timedelta(hours=49),
        gate_pass=True,
        v2_rows=100,
    )
    args = _build_args(
        quality_snapshot=snapshot_path,
        max_snapshot_age_hours=1.0,
        artifact_path=tmp_path / "artifact.json",
        metrics_out=tmp_path / "metrics.json",
    )

    code = asyncio.run(train_eta_model.run(args))

    assert code == 5


def test_strict_data_quality_fails_for_v2_when_snapshot_rows_not_positive(tmp_path):
    snapshot_path = tmp_path / "quality_snapshot.json"
    _write_snapshot(
        path=snapshot_path,
        generated_at=datetime.now(timezone.utc),
        gate_pass=True,
        v2_rows=0,
    )
    args = _build_args(
        quality_snapshot=snapshot_path,
        feature_version="v2",
        artifact_path=tmp_path / "artifact.json",
        metrics_out=tmp_path / "metrics.json",
    )

    code = asyncio.run(train_eta_model.run(args))

    assert code == 5


def test_strict_data_quality_passes_preflight_with_good_snapshot_and_rows(tmp_path, monkeypatch):
    snapshot_path = tmp_path / "quality_snapshot.json"
    _write_snapshot(
        path=snapshot_path,
        generated_at=datetime.now(timezone.utc),
        gate_pass=True,
        v2_rows=120,
    )

    async def _fake_load_dataset_rows(feature_version: str):
        assert feature_version == "v2"
        return [
            {
                "segment_key": "seg-1",
                "travel_time_sec": 60.0,
                "distance_m": 500.0,
                "avg_speed_kph": 30.0,
            },
            {
                "segment_key": "seg-2",
                "travel_time_sec": 80.0,
                "distance_m": 600.0,
                "avg_speed_kph": 27.0,
            },
            {
                "segment_key": "seg-3",
                "travel_time_sec": 70.0,
                "distance_m": 550.0,
                "avg_speed_kph": 28.0,
            },
        ]

    def _fake_build_eta_model_artifact(train_rows, model_version=None, holdout_rows=0):
        return {
            "model_name": "eta-model",
            "model_version": model_version or "test-model-v1",
            "holdout_rows": holdout_rows,
            "trained_rows": len(train_rows),
        }

    def _fake_evaluate_eta_model(_artifact, _rows):
        return {
            "baseline": {"mae": 12.0, "mape": 0.20, "error_p95_sec": 24.0},
            "model": {"mae": 11.0, "mape": 0.18, "error_p95_sec": 20.0},
            "relative_gain_mape": 0.10,
        }

    async def _fake_register_eta_model(**_kwargs):
        return None

    monkeypatch.setattr(train_eta_model, "_load_dataset_rows", _fake_load_dataset_rows)
    monkeypatch.setattr(train_eta_model, "build_eta_model_artifact", _fake_build_eta_model_artifact)
    monkeypatch.setattr(train_eta_model, "evaluate_eta_model", _fake_evaluate_eta_model)
    monkeypatch.setattr(train_eta_model, "_register_eta_model", _fake_register_eta_model)

    artifact_path = tmp_path / "artifact.json"
    metrics_out = tmp_path / "metrics.json"
    args = _build_args(
        quality_snapshot=snapshot_path,
        feature_version="v2",
        min_rows=2,
        artifact_path=artifact_path,
        metrics_out=metrics_out,
    )

    code = asyncio.run(train_eta_model.run(args))

    assert code == 0
    assert artifact_path.exists()
    assert metrics_out.exists()
