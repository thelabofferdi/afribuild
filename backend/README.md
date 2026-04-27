# AfiBuild Backend MVP Notes

## API contracts (new in this cycle)

### Routing
- `POST /v1/routing/compute`
- Request example:
```json
{
  "origin": {"lat": 6.37, "lng": 2.43},
  "destination": {"lat": 6.45, "lng": 2.50},
  "mode": "voiture",
  "options": {
    "alternatives": 3,
    "avoid_categories": ["incident", "flood"],
    "prefer_fastest": true
  }
}
```
- Response contains `alternatives[]` with `geometry`, `distance_m`, `duration_s`, `score`, `confidence_score`, `penalty_reasons`, and `cached`.

### Alerts
- `POST /v1/alerts/subscriptions`
- `GET /v1/alerts?cursor=<cursor>&limit=20`
- `GET /v1/alerts/ws` (websocket; auth via `?token=<jwt>` or `Authorization: Bearer <jwt>`)
- Polling response format:
```json
{
  "data": {
    "items": [{"id": "...", "source": "contribution.published", "created_at": "..."}],
    "meta": {"next_cursor": "2026-01-01T00:00:00+00:00|<uuid>"}
  }
}
```

### Structured contribution reports
- `POST /v1/contributions/voice-report`
- `POST /v1/contributions/photo-report`
- Both endpoints always create contributions in `draft` status and return:
  - `contribution`: saved draft
  - `suggested`: AI extracted fields (`incident_type`, `severity`, `summary`, inferred location, confidence)
  - `confirmed`: user-confirmed fields supplied in request

## Rate limits (route-level)
- `POST /v1/routing/compute`: `40/minute`
- `POST /v1/alerts/subscriptions`: `20/minute`
- `GET /v1/alerts`: `60/minute`
- `POST /v1/contributions/voice-report`: `20/minute`
- `POST /v1/contributions/photo-report`: `20/minute`
- Existing auth/ai limits remain unchanged.

## Local-first verification (Docker)

- Start from `backend/` and run:
  - `bash scripts/local_mvp_verify.sh`
- The script performs:
  1. `docker compose build api`
  2. `docker compose up -d db redis minio`
  3. lint + MVP tests inside container (`ruff` + `pytest`)
- MVP tests covered by script:
  - `tests/test_auth.py`
  - `tests/test_health.py`
  - `tests/test_routing.py`
  - `tests/test_alerts.py`
  - `tests/test_reports.py`
- Optional routing latency probe (p95 target `< 800ms`):
  - provide `ROUTING_ACCESS_TOKEN`, then rerun script
  - or run probe directly: `docker compose run --rm api python scripts/routing_p95_probe.py --base-url http://api:8000 --token <jwt>`

## Local visible console

- Launch stack from `backend/`:
  - `docker compose up -d`
- Open `http://localhost:8000/demo`.
- The console exposes end-to-end local interactions for:
  - auth (`register/login`),
  - health (`/health`),
  - routing compute (`/v1/routing/compute`),
  - alerts subscription/polling/websocket,
  - voice/photo draft reports.

## OpenAPI export and SDK generation (Docker-first)

- Export OpenAPI from the running local API (no host Python dependency):
  - `bash scripts/export_openapi.sh`
  - Output: `backend/.artifacts/openapi/openapi.json`
- Generate TypeScript SDK (`typescript-fetch`) with Dockerized OpenAPI Generator:
  - `bash scripts/generate_client_sdk.sh`
  - Output: `backend/.artifacts/sdk/typescript-fetch/`
- Useful toggles:
  - `OPENAPI_OUT=/custom/path/openapi.json bash scripts/export_openapi.sh`
  - `GENERATE_SDK_DRY_RUN=1 bash scripts/generate_client_sdk.sh` (print command only)
  - `OPENAPI_IN=... SDK_OUT=... bash scripts/generate_client_sdk.sh`
- Optional integration in verification script (disabled by default):
  - `OPENAPI_EXPORT_ENABLED=1 bash scripts/verify_backend.sh`
  - `OPENAPI_EXPORT_ENABLED=1 SDK_GENERATE_ENABLED=1 SDK_GENERATE_DRY_RUN=1 bash scripts/verify_backend.sh`

## Ops and runbook

### Nightly unattended run
- Launch from `backend/`:
  - `bash scripts/nightly_foundations_training.sh`
- Generated artifacts per run:
  - Run directory: `backend/.artifacts/nightly/<UTC_RUN_ID>/`
  - Log: `backend/.artifacts/nightly/<UTC_RUN_ID>/nightly.log`
  - Data foundations artifacts: `backend/.artifacts/nightly/<UTC_RUN_ID>/data_foundations/`
  - Training artifacts: `backend/.artifacts/nightly/<UTC_RUN_ID>/model/eta_model_v1.json` and `backend/.artifacts/nightly/<UTC_RUN_ID>/model/eta_model_metrics.json`
  - Run summary: `backend/.artifacts/nightly/<UTC_RUN_ID>/run_summary.json`
  - Latest symlink: `backend/.artifacts/nightly/latest`
- Lock behavior:
  - A non-blocking `flock` lock at `backend/.artifacts/nightly/nightly.lock` prevents overlapping runs.
  - If a lock is already held, the script exits immediately with code `99`.
- Failure and exit behavior:
  - Infra readiness checks gate execution before pipeline stages.
  - Data foundations runs in strict mode with bounded retries/backoff; training runs strict gates + strict data quality with bounded retries/backoff.
  - Exit `0` means success; non-zero means failure (`20` data foundations stage failed after retries, `30` training stage failed after retries, other non-zero codes indicate setup/readiness errors).
  - `run_summary.json` is always written on exit with stage statuses, attempts, timestamps, paths, and final exit code.

### Redis down during login (fail-closed)
- Expected behavior: `/v1/auth/login` returns `429` with `AUTH_REDIS_FAIL_MESSAGE`.
- Security rationale: brute-force protection must not fail open.
- Signals:
  - `/health` returns `degraded` (if DB up)
  - `auth_redis_errors_total` increases
- Action:
  1. Restore Redis connectivity.
  2. Verify `/health` returns `ok`.
  3. Confirm `auth_redis_errors_total` stops increasing.

### AI provider down
- Voice/photo-report and enrichment flows degrade to safe defaults.
- Contributions still created as `draft`; `suggested.provider_status` is `degraded`.
- Action:
  1. Check provider credentials and upstream status.
  2. Keep manual moderation/confirmation path active.

### Routing provider timeout/down
- Routing service falls back to internal geometry generation and returns alternatives.
- Response includes a fallback reason in `penalty_reasons`.

### Secret hygiene
- Never commit real keys.
- Keep `.env` local only; rotate `AI_API_KEY` if exposure is suspected.
- Use `.env.example` placeholders for onboarding.

## Repository hygiene note
- `backend/alembic_root_backup/` is not used by Alembic runtime (`alembic.ini` points to `backend/alembic`).
- If present and root-owned, remove it with privileged cleanup outside this process:
  - `sudo rm -rf backend/alembic_root_backup`
