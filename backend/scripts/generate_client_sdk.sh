#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OPENAPI_IN="${OPENAPI_IN:-${ROOT_DIR}/.artifacts/openapi/openapi.json}"
SDK_OUT="${SDK_OUT:-${ROOT_DIR}/.artifacts/sdk/typescript-fetch}"
GENERATOR_IMAGE="${GENERATOR_IMAGE:-openapitools/openapi-generator-cli:v7.14.0}"
GENERATOR_NAME="${GENERATOR_NAME:-typescript-fetch}"
ADDITIONAL_PROPERTIES="${ADDITIONAL_PROPERTIES:-supportsES6=true,typescriptThreePlus=true}"
OPENAPI_NORMALIZER="${OPENAPI_NORMALIZER:-DISABLE_ALL=true}"
EXPORT_IF_MISSING="${EXPORT_IF_MISSING:-1}"
GENERATE_SDK_DRY_RUN="${GENERATE_SDK_DRY_RUN:-0}"

if ! command -v docker >/dev/null 2>&1; then
  echo "[error] Docker is not installed or not in PATH." >&2
  exit 1
fi

if [[ "${OPENAPI_IN}" != /* ]]; then
  OPENAPI_IN="${ROOT_DIR}/${OPENAPI_IN}"
fi

if [[ "${SDK_OUT}" != /* ]]; then
  SDK_OUT="${ROOT_DIR}/${SDK_OUT}"
fi

if [[ "${OPENAPI_IN}" != "${ROOT_DIR}/"* ]]; then
  echo "[error] OPENAPI_IN must resolve under ${ROOT_DIR}" >&2
  exit 1
fi

if [[ "${SDK_OUT}" != "${ROOT_DIR}/"* ]]; then
  echo "[error] SDK_OUT must resolve under ${ROOT_DIR}" >&2
  exit 1
fi

if [[ ! -f "${OPENAPI_IN}" ]]; then
  if [[ "${EXPORT_IF_MISSING}" == "1" ]]; then
    echo "[step] OpenAPI spec not found, exporting first"
    OPENAPI_OUT="${OPENAPI_IN}" bash "${ROOT_DIR}/scripts/export_openapi.sh"
  else
    echo "[error] OpenAPI input file not found: ${OPENAPI_IN}" >&2
    echo "[hint] Run scripts/export_openapi.sh or set EXPORT_IF_MISSING=1" >&2
    exit 1
  fi
fi

mkdir -p "${SDK_OUT}"

docker_cmd=(
  docker run --rm
  -u "$(id -u):$(id -g)"
  -v "${ROOT_DIR}:/local"
  "${GENERATOR_IMAGE}"
  generate
  -i "/local/${OPENAPI_IN#${ROOT_DIR}/}"
  -g "${GENERATOR_NAME}"
  -o "/local/${SDK_OUT#${ROOT_DIR}/}"
  --additional-properties "${ADDITIONAL_PROPERTIES}"
  --openapi-normalizer "${OPENAPI_NORMALIZER}"
)

if [[ "${GENERATE_SDK_DRY_RUN}" == "1" ]]; then
  echo "[info] Dry-run enabled; command not executed."
  printf ' %q' "${docker_cmd[@]}"
  printf '\n'
  exit 0
fi

echo "[step] Generate ${GENERATOR_NAME} client SDK"
"${docker_cmd[@]}"
echo "[ok] SDK generated at ${SDK_OUT}"
