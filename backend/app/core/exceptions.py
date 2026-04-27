import uuid
from fastapi import Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from app.core.responses import ErrorCode, ERROR_HTTP_MAP


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int | None = None):
        self.code = code
        self.message = message
        self.status_code = status_code or ERROR_HTTP_MAP.get(code, 500)


def _error_body(code: str, message: str, request_id: str) -> dict:
    return {
        "data": None,
        "meta": {},
        "error": {"code": code, "message": message},
        "request_id": request_id,
    }


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    rid = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_body(exc.code, exc.message, rid),
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    rid = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    return JSONResponse(
        status_code=422,
        content=_error_body(ErrorCode.VALIDATION_ERROR, str(exc.errors()), rid),
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    rid = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    return JSONResponse(
        status_code=500,
        content=_error_body(ErrorCode.INTERNAL_ERROR, "Internal server error", rid),
    )
