#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_BASE="${API_BASE:-http://localhost:8000}"
PASSWORD="${DEMO_PASSWORD:-Password123}"
RUN_ID="${DEMO_RUN_ID:-$(date +%s)}"
REPORTER_EMAIL="${DEMO_REPORTER_EMAIL:-demo-reporter-${RUN_ID}@example.com}"
MODERATOR_EMAIL="${DEMO_MODERATOR_EMAIL:-demo-moderator-${RUN_ID}@example.com}"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

request() {
  local method="$1"
  local path="$2"
  local out_file="$3"
  shift 3

  local status
  status="$(curl -sS -o "${out_file}" -w '%{http_code}' -X "${method}" "${API_BASE}${path}" "$@")"
  if [[ "${status}" -lt 200 || "${status}" -ge 300 ]]; then
    printf 'Request failed: %s %s -> HTTP %s\n' "${method}" "${path}" "${status}" >&2
    python -m json.tool "${out_file}" >&2 || cat "${out_file}" >&2
    exit 1
  fi
  printf 'OK %s %s -> HTTP %s\n' "${method}" "${path}" "${status}"
}

json_field() {
  local file="$1"
  local path="$2"
  python - "${file}" "${path}" <<'PY'
import json
import sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
value = data
for part in sys.argv[2].split("."):
    value = value[int(part)] if part.isdigit() else value[part]
print(value)
PY
}

json_pretty() {
  python -m json.tool "$1"
}

printf '\n== AfiBuild MVP backend demo ==\n'
printf 'API_BASE=%s\n' "${API_BASE}"
printf 'reporter=%s\n' "${REPORTER_EMAIL}"
printf 'moderator=%s\n\n' "${MODERATOR_EMAIL}"

health_file="${TMP_DIR}/health.json"
request GET "/health" "${health_file}"
json_pretty "${health_file}"

reporter_register="${TMP_DIR}/reporter_register.json"
request POST "/v1/auth/register" "${reporter_register}" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"${REPORTER_EMAIL}\",\"password\":\"${PASSWORD}\",\"consent\":true}"

moderator_register="${TMP_DIR}/moderator_register.json"
request POST "/v1/auth/register" "${moderator_register}" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"${MODERATOR_EMAIL}\",\"password\":\"${PASSWORD}\",\"consent\":true}"

if command -v docker >/dev/null 2>&1 && [[ "${DEMO_PROMOTE_MODERATOR:-1}" == "1" ]]; then
  printf '\n== Promote moderator in local Docker database ==\n'
  (cd "${ROOT_DIR}" && docker compose exec -T db psql -U afribuild -d afribuild -c "UPDATE users SET role = 'moderator'::userrole WHERE email = '${MODERATOR_EMAIL}';")
else
  printf 'Skipping local DB moderator promotion. Set DEMO_PROMOTE_MODERATOR=1 and run from Docker-backed backend for full demo.\n'
fi

reporter_login="${TMP_DIR}/reporter_login.json"
request POST "/v1/auth/login" "${reporter_login}" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"${REPORTER_EMAIL}\",\"password\":\"${PASSWORD}\"}"
REPORTER_TOKEN="$(json_field "${reporter_login}" data.access_token)"

moderator_login="${TMP_DIR}/moderator_login.json"
request POST "/v1/auth/login" "${moderator_login}" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"${MODERATOR_EMAIL}\",\"password\":\"${PASSWORD}\"}"
MODERATOR_TOKEN="$(json_field "${moderator_login}" data.access_token)"

printf '\n== Create terrain report ==\n'
contribute_file="${TMP_DIR}/contribute.json"
request POST "/v1/contribute" "${contribute_file}" \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${REPORTER_TOKEN}" \
  -H "Idempotency-Key: demo-${RUN_ID}" \
  -d '{"kind":"text","title":"Route inondée près du marché","body":"La route est partiellement impraticable après la pluie.","category":"incident","lat":6.37,"lng":2.43}'
CONTRIBUTION_ID="$(json_field "${contribute_file}" data.contribution.id)"
json_pretty "${contribute_file}"

printf '\n== Check contribution status ==\n'
status_file="${TMP_DIR}/status.json"
request GET "/v1/contributions/${CONTRIBUTION_ID}/status" "${status_file}" \
  -H "Authorization: Bearer ${REPORTER_TOKEN}"
json_pretty "${status_file}"

printf '\n== Submit contribution ==\n'
submit_file="${TMP_DIR}/submit.json"
request POST "/v1/contributions/${CONTRIBUTION_ID}/submit" "${submit_file}" \
  -H "Authorization: Bearer ${REPORTER_TOKEN}"
json_pretty "${submit_file}"

printf '\n== Approve contribution as moderator ==\n'
decision_file="${TMP_DIR}/decision.json"
request POST "/v1/moderation/decisions" "${decision_file}" \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${MODERATOR_TOKEN}" \
  -d "{\"contribution_id\":\"${CONTRIBUTION_ID}\",\"decision\":\"approve\",\"reason_code\":\"demo_validated\"}"
json_pretty "${decision_file}"

printf '\n== Read public feed viewport ==\n'
feed_file="${TMP_DIR}/feed.json"
request GET "/v1/feed/viewport?min_lat=6.30&max_lat=6.50&min_lng=2.30&max_lng=2.55&limit=10" "${feed_file}"
json_pretty "${feed_file}"

printf '\n== Read public alerts bbox ==\n'
alerts_file="${TMP_DIR}/alerts.json"
request GET "/v1/alerts/public/bbox?min_lat=6.30&max_lat=6.50&min_lng=2.30&max_lng=2.55" "${alerts_file}"
json_pretty "${alerts_file}"

printf '\n== Compute contextual route ==\n'
routing_file="${TMP_DIR}/routing.json"
request POST "/v1/routing/compute" "${routing_file}" \
  -H 'Content-Type: application/json' \
  -d '{"origin":{"lat":6.36,"lng":2.42},"destination":{"lat":6.45,"lng":2.50},"mode":"voiture","options":{"alternatives":3,"avoid_categories":["incident"],"prefer_fastest":true}}'
json_pretty "${routing_file}"

printf '\nDemo completed. Contribution ID: %s\n' "${CONTRIBUTION_ID}"
