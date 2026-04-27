#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROFILE="${PROFILE:-mvp}"

MVP_TESTS=(
  tests/test_auth.py
  tests/test_health.py
  tests/test_routing.py
  tests/test_alerts.py
  tests/test_alerts_public_bbox.py
  tests/test_alerts_public_ws.py
  tests/test_feed_viewport.py
  tests/test_feed_ws.py
  tests/test_reports.py
  tests/test_demo.py
  tests/test_contributions_public.py
  tests/test_guest_access_control.py
  tests/test_guest_and_platform.py
  tests/test_prd_v1_contracts.py
  tests/test_contract_ml_api.py
  tests/test_trip_map_matching.py
  tests/test_trips.py
  tests/test_me_map_traces.py
  tests/test_map_heat_traffic.py
  tests/test_risk_zones.py
  tests/test_data_foundations.py
  tests/test_open_data_catalog.py
)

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

if ! command -v docker >/dev/null 2>&1; then
  echo "[error] Docker is not installed or not in PATH." >&2
  exit 1
fi

if [[ "${PROFILE}" != "mvp" && "${PROFILE}" != "full" ]]; then
  echo "[error] PROFILE must be 'mvp' or 'full' (received: ${PROFILE})" >&2
  exit 1
fi

cd "${ROOT_DIR}"

echo "[step] Build API image"
docker compose build api

echo "[step] Start infra services (db, redis, minio)"
docker compose up -d db redis minio

echo "[step] Readiness checks (db, redis)"
retry_until_ok "database ready" 30 2 docker compose exec -T db pg_isready -U afribuild -d afribuild
retry_until_ok "redis ready" 30 2 docker compose exec -T redis redis-cli ping

echo "[step] Start API service"
docker compose up -d api

echo "[step] Readiness checks (api)"
retry_until_ok "api live endpoint ready" 30 2 docker compose run --rm api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://api:8000/live', timeout=2).getcode()==200 else 1)"
retry_until_ok "api ready endpoint ready" 30 2 docker compose run --rm api python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://api:8000/ready', timeout=2).getcode()==200 else 1)"

echo "[step] Lint inside Docker"
docker compose run --rm api sh -lc "pip install --no-cache-dir -e .[dev] ruff && python -m ruff check app tests scripts"

if [[ "${PROFILE}" == "mvp" ]]; then
  echo "[step] Run MVP test profile inside Docker"
  mvp_test_list="${MVP_TESTS[*]}"
  docker compose run --rm api sh -lc "pip install --no-cache-dir -e .[dev] && python -m pytest -q ${mvp_test_list}"
else
  echo "[step] Run full test profile inside Docker"
  docker compose run --rm api sh -lc "pip install --no-cache-dir -e .[dev] && python -m pytest -q tests"
fi

OPENAPI_EXPORT_ENABLED="${OPENAPI_EXPORT_ENABLED:-0}"
SDK_GENERATE_ENABLED="${SDK_GENERATE_ENABLED:-0}"
SDK_GENERATE_DRY_RUN="${SDK_GENERATE_DRY_RUN:-1}"

if [[ "${OPENAPI_EXPORT_ENABLED}" == "1" ]]; then
  echo "[step] Export OpenAPI artifact"
  bash scripts/export_openapi.sh
else
  echo "[info] OPENAPI_EXPORT_ENABLED is not 1. Skipping OpenAPI export."
fi

if [[ "${SDK_GENERATE_ENABLED}" == "1" ]]; then
  echo "[step] Generate SDK artifact"
  GENERATE_SDK_DRY_RUN="${SDK_GENERATE_DRY_RUN}" bash scripts/generate_client_sdk.sh
else
  echo "[info] SDK_GENERATE_ENABLED is not 1. Skipping SDK generation."
fi

PERF_PROBE_ENABLED="${PERF_PROBE_ENABLED:-0}"
PERF_PROBE_SAMPLES="${PERF_PROBE_SAMPLES:-25}"
PERF_PROBE_WARMUP="${PERF_PROBE_WARMUP:-3}"
PERF_PROBE_TIMEOUT="${PERF_PROBE_TIMEOUT:-4.0}"
PERF_PROBE_TARGET_MS="${PERF_PROBE_TARGET_MS:-800}"
PERF_PROBE_MAX_FAIL_RATE="${PERF_PROBE_MAX_FAIL_RATE:-0.2}"
PERF_PROBE_MIN_SUCCESS="${PERF_PROBE_MIN_SUCCESS:-15}"
PERF_PROBE_JSON_OUT="${PERF_PROBE_JSON_OUT:-}"

if [[ "${PERF_PROBE_ENABLED}" == "1" ]]; then
  if [[ -z "${ROUTING_ACCESS_TOKEN:-}" ]]; then
    echo "[warn] PERF_PROBE_ENABLED=1 but ROUTING_ACCESS_TOKEN is not set. Skipping perf probe."
  else
    echo "[step] Run routing p95 probe from Docker network"
    probe_args=(
      python
      scripts/routing_p95_probe.py
      --base-url
      http://api:8000
      --samples
      "${PERF_PROBE_SAMPLES}"
      --warmup
      "${PERF_PROBE_WARMUP}"
      --timeout
      "${PERF_PROBE_TIMEOUT}"
      --target-ms
      "${PERF_PROBE_TARGET_MS}"
      --max-fail-rate
      "${PERF_PROBE_MAX_FAIL_RATE}"
      --min-success
      "${PERF_PROBE_MIN_SUCCESS}"
      --token
      "${ROUTING_ACCESS_TOKEN}"
    )
    if [[ -n "${PERF_PROBE_JSON_OUT}" ]]; then
      probe_args+=(--json-out "${PERF_PROBE_JSON_OUT}")
    fi
    docker compose run --rm api "${probe_args[@]}"
  fi
else
  echo "[info] PERF_PROBE_ENABLED is not 1. Skipping routing perf probe."
fi

echo "[ok] Backend verification completed (profile=${PROFILE})"
