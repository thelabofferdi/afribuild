#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${ROOT_DIR}/.artifacts/logs"
mkdir -p "${LOG_DIR}"

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
log_file="${LOG_DIR}/data_foundations_${timestamp}.log"

echo "[step] Start services required for data foundations"
docker compose -f "${ROOT_DIR}/docker-compose.yml" up -d db redis minio api

echo "[step] Run data foundations job"
docker compose -f "${ROOT_DIR}/docker-compose.yml" run --rm \
  --workdir /app \
  -e PYTHONPATH=/app \
  api \
  python scripts/data_foundations_job.py "$@" 2>&1 | tee "${log_file}"

echo "[ok] Data foundations job completed"
echo "[info] Log file: ${log_file}"
