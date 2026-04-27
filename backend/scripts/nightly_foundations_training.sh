#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${ROOT_DIR}/docker-compose.yml"
NIGHTLY_ROOT="${ROOT_DIR}/.artifacts/nightly"
LOCK_FILE="${NIGHTLY_ROOT}/nightly.lock"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-3}"
BACKOFF_SECONDS="${BACKOFF_SECONDS:-5}"

RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)"
RUN_DIR="${NIGHTLY_ROOT}/${RUN_ID}"
LOG_FILE="${RUN_DIR}/nightly.log"
SUMMARY_FILE="${RUN_DIR}/run_summary.json"
LATEST_LINK="${NIGHTLY_ROOT}/latest"

DATA_ARTIFACT_DIR="${RUN_DIR}/data_foundations"
MODEL_ARTIFACT_PATH="${RUN_DIR}/model/eta_model_v1.json"
MODEL_METRICS_PATH="${RUN_DIR}/model/eta_model_metrics.json"
QUALITY_SNAPSHOT_PATH="${DATA_ARTIFACT_DIR}/quality_snapshot.json"

SCRIPT_STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
SCRIPT_FINISHED_AT=""
EXIT_CODE=0
OVERALL_STATUS="running"

DATA_STATUS="pending"
DATA_ATTEMPTS=0
DATA_STARTED_AT=""
DATA_FINISHED_AT=""

TRAIN_STATUS="pending"
TRAIN_ATTEMPTS=0
TRAIN_STARTED_AT=""
TRAIN_FINISHED_AT=""

mkdir -p "${NIGHTLY_ROOT}" "${RUN_DIR}" "${RUN_DIR}/model"
exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
  echo "[error] Nightly run already in progress (lock: ${LOCK_FILE})" >&2
  exit 99
fi

mkdir -p "${RUN_DIR}" "${RUN_DIR}/model"
ln -sfn "${RUN_DIR}" "${LATEST_LINK}"

exec > >(tee -a "${LOG_FILE}") 2>&1

write_summary() {
  SCRIPT_FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  RUN_ID="${RUN_ID}" \
  OVERALL_STATUS="${OVERALL_STATUS}" \
  SCRIPT_STARTED_AT="${SCRIPT_STARTED_AT}" \
  SCRIPT_FINISHED_AT="${SCRIPT_FINISHED_AT}" \
  EXIT_CODE="${EXIT_CODE}" \
  RUN_DIR="${RUN_DIR}" \
  LOG_FILE="${LOG_FILE}" \
  SUMMARY_FILE="${SUMMARY_FILE}" \
  LATEST_LINK="${LATEST_LINK}" \
  LOCK_FILE="${LOCK_FILE}" \
  DATA_STATUS="${DATA_STATUS}" \
  DATA_ATTEMPTS="${DATA_ATTEMPTS}" \
  DATA_STARTED_AT="${DATA_STARTED_AT}" \
  DATA_FINISHED_AT="${DATA_FINISHED_AT}" \
  DATA_ARTIFACT_DIR="${DATA_ARTIFACT_DIR}" \
  QUALITY_SNAPSHOT_PATH="${QUALITY_SNAPSHOT_PATH}" \
  TRAIN_STATUS="${TRAIN_STATUS}" \
  TRAIN_ATTEMPTS="${TRAIN_ATTEMPTS}" \
  TRAIN_STARTED_AT="${TRAIN_STARTED_AT}" \
  TRAIN_FINISHED_AT="${TRAIN_FINISHED_AT}" \
  MODEL_ARTIFACT_PATH="${MODEL_ARTIFACT_PATH}" \
  MODEL_METRICS_PATH="${MODEL_METRICS_PATH}" \
  python3 - <<'PY'
import json
import os
from pathlib import Path

summary = {
    "run_id": os.environ["RUN_ID"],
    "status": os.environ["OVERALL_STATUS"],
    "started_at": os.environ["SCRIPT_STARTED_AT"],
    "finished_at": os.environ["SCRIPT_FINISHED_AT"],
    "exit_code": int(os.environ["EXIT_CODE"]),
    "paths": {
        "run_dir": os.environ["RUN_DIR"],
        "log_file": os.environ["LOG_FILE"],
        "summary_file": os.environ["SUMMARY_FILE"],
        "latest_symlink": os.environ["LATEST_LINK"],
        "lock_file": os.environ["LOCK_FILE"],
    },
    "stages": {
        "data_foundations": {
            "status": os.environ["DATA_STATUS"],
            "attempts": int(os.environ["DATA_ATTEMPTS"]),
            "started_at": os.environ["DATA_STARTED_AT"],
            "finished_at": os.environ["DATA_FINISHED_AT"],
            "artifact_dir": os.environ["DATA_ARTIFACT_DIR"],
            "quality_snapshot": os.environ["QUALITY_SNAPSHOT_PATH"],
        },
        "train_eta_model": {
            "status": os.environ["TRAIN_STATUS"],
            "attempts": int(os.environ["TRAIN_ATTEMPTS"]),
            "started_at": os.environ["TRAIN_STARTED_AT"],
            "finished_at": os.environ["TRAIN_FINISHED_AT"],
            "artifact_path": os.environ["MODEL_ARTIFACT_PATH"],
            "metrics_path": os.environ["MODEL_METRICS_PATH"],
            "quality_snapshot": os.environ["QUALITY_SNAPSHOT_PATH"],
        },
    },
}

summary_path = Path(os.environ["SUMMARY_FILE"])
summary_path.parent.mkdir(parents=True, exist_ok=True)
summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
PY
}

on_exit() {
  local rc=$?
  EXIT_CODE=${rc}
  if [[ ${rc} -eq 0 ]]; then
    OVERALL_STATUS="success"
  elif [[ "${OVERALL_STATUS}" == "running" ]]; then
    OVERALL_STATUS="failed"
  fi
  write_summary
  exit "${rc}"
}
trap on_exit EXIT

retry_with_backoff() {
  local stage="$1"
  local max_attempts="$2"
  local sleep_seconds="$3"
  local fn_name="$4"

  local attempt=1
  while (( attempt <= max_attempts )); do
    echo "[step] ${stage}: attempt ${attempt}/${max_attempts}"
    if "${fn_name}"; then
      echo "[ok] ${stage} succeeded on attempt ${attempt}"
      return 0
    fi

    if (( attempt == max_attempts )); then
      echo "[error] ${stage} failed after ${max_attempts} attempts"
      return 1
    fi

    local wait_time=$((sleep_seconds * attempt))
    echo "[warn] ${stage} failed on attempt ${attempt}; retrying in ${wait_time}s"
    sleep "${wait_time}"
    attempt=$((attempt + 1))
  done
}

retry_until_ok() {
  local description="$1"
  local max_attempts="$2"
  local sleep_seconds="$3"
  shift 3

  local attempt=1
  while (( attempt <= max_attempts )); do
    if "$@" >/dev/null 2>&1; then
      echo "[ok] ${description}"
      return 0
    fi

    echo "[wait] ${description} (${attempt}/${max_attempts})"
    attempt=$((attempt + 1))
    sleep "${sleep_seconds}"
  done

  echo "[error] ${description} check timed out" >&2
  return 1
}

run_data_foundations_stage() {
  DATA_ATTEMPTS=$((DATA_ATTEMPTS + 1))
  if [[ -z "${DATA_STARTED_AT}" ]]; then
    DATA_STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  fi

  if docker compose -f "${COMPOSE_FILE}" run --rm \
    --workdir /app \
    -e PYTHONPATH=/app \
    api \
    python scripts/data_foundations_job.py \
    --strict \
    --run-id "${RUN_ID}" \
    --artifact-dir "${DATA_ARTIFACT_DIR}" \
    --quality-snapshot-out "${QUALITY_SNAPSHOT_PATH}"; then
    DATA_STATUS="success"
    DATA_FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    return 0
  fi

  DATA_STATUS="failed"
  DATA_FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  return 1
}

run_train_stage() {
  TRAIN_ATTEMPTS=$((TRAIN_ATTEMPTS + 1))
  if [[ -z "${TRAIN_STARTED_AT}" ]]; then
    TRAIN_STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  fi

  if docker compose -f "${COMPOSE_FILE}" run --rm \
    --workdir /app \
    -e PYTHONPATH=/app \
    api \
    python scripts/train_eta_model.py \
    --run-id "${RUN_ID}" \
    --strict-gain \
    --strict-non-regression \
    --strict-data-quality \
    --quality-snapshot "${QUALITY_SNAPSHOT_PATH}" \
    --artifact-path "${MODEL_ARTIFACT_PATH}" \
    --metrics-out "${MODEL_METRICS_PATH}"; then
    TRAIN_STATUS="success"
    TRAIN_FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    return 0
  fi

  TRAIN_STATUS="failed"
  TRAIN_FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  return 1
}

if ! command -v docker >/dev/null 2>&1; then
  echo "[error] Docker is not installed or not in PATH." >&2
  exit 1
fi

if ! command -v flock >/dev/null 2>&1; then
  echo "[error] flock is not installed or not in PATH." >&2
  exit 1
fi

echo "[info] nightly run id: ${RUN_ID}"
echo "[info] run directory: ${RUN_DIR}"
echo "[step] Start infra services (db, redis, minio, api)"
docker compose -f "${COMPOSE_FILE}" up -d db redis minio api

echo "[step] Readiness checks"
retry_until_ok "database ready" 30 2 docker compose -f "${COMPOSE_FILE}" exec -T db pg_isready -U afribuild -d afribuild
retry_until_ok "redis ready" 30 2 docker compose -f "${COMPOSE_FILE}" exec -T redis redis-cli ping
retry_until_ok "api live endpoint ready" 30 2 docker compose -f "${COMPOSE_FILE}" run --rm api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://api:8000/live', timeout=2).getcode()==200 else 1)"
retry_until_ok "api ready endpoint ready" 30 2 docker compose -f "${COMPOSE_FILE}" run --rm api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://api:8000/ready', timeout=2).getcode()==200 else 1)"

if ! retry_with_backoff "data foundations" "${MAX_ATTEMPTS}" "${BACKOFF_SECONDS}" run_data_foundations_stage; then
  OVERALL_STATUS="failed"
  exit 20
fi

if ! retry_with_backoff "train eta model" "${MAX_ATTEMPTS}" "${BACKOFF_SECONDS}" run_train_stage; then
  OVERALL_STATUS="failed"
  exit 30
fi

OVERALL_STATUS="success"
echo "[ok] nightly unattended run completed"
echo "[info] log: ${LOG_FILE}"
echo "[info] summary: ${SUMMARY_FILE}"
