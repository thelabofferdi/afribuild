from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

from app.core.exceptions import AppError, app_error_handler, validation_error_handler, unhandled_error_handler
from app.core.middleware import RequestIdMiddleware, SecurityHeadersMiddleware
from app.core.limiter import limiter, rate_limit_handler
from app.core.observability import MetricsMiddleware, metrics_response, set_ml_online_metrics_snapshot
from app.core.config import settings
from app.services import traffic_model_service
from app.services.health_service import get_health_status
from app.api.v1.router_registry import include_v1_routers

APP_DIR = Path(__file__).resolve().parent
DEMO_DIR = APP_DIR / "demo"

app = FastAPI(
    title="AfiBuild API",
    version="1.0.0",
    description="Plateforme de mobilité et cartographie contributive — Bénin",
    openapi_url="/v1/openapi.json",
    docs_url="/v1/docs",
    redoc_url="/v1/redoc",
)

app.state.limiter = limiter
app.add_middleware(MetricsMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOW_ORIGINS,
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=settings.CORS_ALLOW_METHODS,
    allow_headers=settings.CORS_ALLOW_HEADERS,
    expose_headers=settings.CORS_EXPOSE_HEADERS,
)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
app.add_exception_handler(Exception, unhandled_error_handler)

if DEMO_DIR.exists():
    app.mount("/demo-assets", StaticFiles(directory=str(DEMO_DIR)), name="demo-assets")

include_v1_routers(app)


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/demo", status_code=307)


@app.get("/demo", include_in_schema=False)
async def demo_console():
    demo_file = DEMO_DIR / "index.html"
    if not demo_file.exists():
        return JSONResponse(status_code=404, content={"detail": "Demo console unavailable"})
    return FileResponse(demo_file)


@app.get("/health", tags=["ops"])
async def health():
    payload = await get_health_status()
    status = payload["status"]
    if status == "down":
        return JSONResponse(status_code=503, content=payload)
    return JSONResponse(status_code=200, content=payload)


@app.get("/live", tags=["ops"])
async def liveness():
    return JSONResponse(status_code=200, content={"status": "alive"})


@app.get("/ready", tags=["ops"])
async def readiness():
    payload = await get_health_status()
    if payload["status"] != "ok":
        return JSONResponse(status_code=503, content=payload)
    return JSONResponse(status_code=200, content=payload)


@app.get("/metrics", tags=["ops"], include_in_schema=False)
async def metrics():
    try:
        online = await traffic_model_service.get_predict_online_metrics()
        set_ml_online_metrics_snapshot(
            fallback_rate=float(online.get("fallback_rate", 0.0)),
            error_p95_proxy=float(online.get("error_p95_proxy", 0.0)),
            feature_coverage=float(online.get("feature_coverage", 0.0)),
            samples=float(online.get("samples", 0.0)),
        )
    except Exception:
        pass
    return metrics_response()
