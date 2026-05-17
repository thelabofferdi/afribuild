# AfriBuild Agent Notes

## Repo Shape

- This repository is a three-app monorepo: `backend/` (FastAPI API), `frontend/` (Vite React web app), and `mobile/` (Expo Router app).
- There is no root workspace manifest; run commands from the relevant subdirectory.
- Current product direction in the checked-in docs is mobility and cartography for Benin, not a construction marketplace.
- Treat `specs.md` and `sessions.md` as project context, but trust executable config and scripts first.

## Do First

- Read the subproject `README.md`, `package.json` or `pyproject.toml`, and the CI workflow that matches the area you are changing.
- Prefer the repo scripts over ad hoc commands.
- Do not edit generated artifacts such as `backend/.venv/`, `backend/.ruff_cache/`, `frontend/node_modules/`, `frontend/dist/`, `mobile/.expo/`, or `__pycache__/`.

## Frontend

- Web app lives in `frontend/` and uses React + Vite.
- Scripts: `npm run dev`, `npm run build`, `npm run preview`.
- `frontend/src/App.jsx` is the main operations console; `frontend/src/main.jsx` boots the app and registers the optional service worker.

## Backend

- Backend lives in `backend/` and is FastAPI + SQLAlchemy + PostgreSQL/PostGIS + Redis + MinIO.
- Use Docker-first verification: `cd backend && bash scripts/verify_backend.sh`.
- `PROFILE=mvp` runs the MVP test set; `PROFILE=full` runs the full backend test suite.
- `backend/scripts/local_mvp_verify.sh` is just a wrapper around `verify_backend.sh` with `PERF_PROBE_ENABLED=1`.
- `backend/docker-compose.yml` brings up `db`, `redis`, `minio`, and `api`; the API listens on port `8000`.
- `backend/app/main.py` redirects `/` to `/demo`, serves `/demo`, and exposes `/health`, `/live`, `/ready`, and `/metrics`.
- `backend/scripts/verify_backend.sh` installs `.[dev]` inside the API container, runs `ruff`, then `pytest`.
- `backend/alembic/versions/` is the migration history; do not hand-edit generated revisions unless you are intentionally changing schema history.

## Mobile

- Mobile app lives in `mobile/` and uses Expo SDK 54 with Expo Router.
- Scripts: `npm run start`, `npm run android`, `npm run ios`, `npm run web`, `npm run typecheck`.
- `mobile/app/_layout.tsx` is the root navigator; `mobile/app/index.tsx` redirects based on onboarding and auth state.
- `mobile/src/core/` contains the API client, auth/session state, offline queue, telemetry, map utilities, and UI state.

## CI And Verification

- `.github/workflows/ci.yml` builds and sanity-checks the backend with Docker, runs Alembic upgrade/downgrade, then runs `backend/scripts/verify_backend.sh` with `PROFILE=full`.
- `.github/workflows/perf.yml` runs the routing p95 probe from the Docker network.
- If you change backend behavior, verify with the backend script before touching web or mobile consumers.

## Workflow Notes

- Keep changes minimal and local to the affected subproject unless the API contract changes.
- If a docs file conflicts with code or scripts, follow the code and scripts.
- When adding new backend behavior, update the matching mobile and frontend client code only if the API surface changes.
