#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACT_DIR="${ROOT_DIR}/.artifacts/openapi"
OPENAPI_OUT="${OPENAPI_OUT:-${ARTIFACT_DIR}/openapi.json}"
API_BASE_URL="${API_BASE_URL:-http://api:8000}"
READINESS_PATH="${READINESS_PATH:-/live}"
OPENAPI_PATH="${OPENAPI_PATH:-/v1/openapi.json}"
MAX_ATTEMPTS="${MAX_ATTEMPTS:-30}"
SLEEP_SECONDS="${SLEEP_SECONDS:-2}"

if ! command -v docker >/dev/null 2>&1; then
  echo "[error] Docker is not installed or not in PATH." >&2
  exit 1
fi

if [[ "${OPENAPI_OUT}" != /* ]]; then
  OPENAPI_OUT="${ROOT_DIR}/${OPENAPI_OUT}"
fi

mkdir -p "$(dirname "${OPENAPI_OUT}")"

echo "[step] Start Docker services needed by API"
docker compose -f "${ROOT_DIR}/docker-compose.yml" up -d db redis minio api

echo "[step] Wait for API readiness (${API_BASE_URL}${READINESS_PATH})"
attempt=1
while (( attempt <= MAX_ATTEMPTS )); do
  if docker compose -f "${ROOT_DIR}/docker-compose.yml" run --rm api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('${API_BASE_URL}${READINESS_PATH}', timeout=2).getcode()==200 else 1)" >/dev/null 2>&1; then
    echo "[ok] API is reachable"
    break
  fi

  echo "[wait] API not ready yet (${attempt}/${MAX_ATTEMPTS})"
  attempt=$((attempt + 1))
  sleep "${SLEEP_SECONDS}"
done

if (( attempt > MAX_ATTEMPTS )); then
  echo "[error] Timed out waiting for API readiness." >&2
  exit 1
fi

echo "[step] Export OpenAPI schema to ${OPENAPI_OUT}"
tmp_out="$(mktemp)"
trap 'rm -f "${tmp_out}"' EXIT
docker compose -f "${ROOT_DIR}/docker-compose.yml" run --rm api python -c "import json,urllib.request; data=json.loads(urllib.request.urlopen('${API_BASE_URL}${OPENAPI_PATH}', timeout=10).read().decode('utf-8')); print(json.dumps(data, indent=2))" >"${tmp_out}"
mv "${tmp_out}" "${OPENAPI_OUT}"
trap - EXIT

echo "[ok] OpenAPI schema exported: ${OPENAPI_OUT}"
