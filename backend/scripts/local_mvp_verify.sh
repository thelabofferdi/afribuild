#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

echo "[step] Delegate MVP verification to verify_backend.sh"
PROFILE=mvp PERF_PROBE_ENABLED=1 ./scripts/verify_backend.sh

if [[ -z "${ROUTING_ACCESS_TOKEN:-}" ]]; then
  echo "[hint] Export ROUTING_ACCESS_TOKEN with a valid JWT to enable latency checks."
fi

echo "[ok] Local MVP verification completed (compat wrapper)"
