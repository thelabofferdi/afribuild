from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi import Request
from fastapi.responses import JSONResponse
import uuid

limiter = Limiter(key_func=get_remote_address, default_limits=["200/minute"])


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    rid = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    return JSONResponse(
        status_code=429,
        content={
            "data": None,
            "meta": {},
            "error": {"code": "RATE_LIMITED", "message": str(exc.detail)},
            "request_id": rid,
        },
    )
