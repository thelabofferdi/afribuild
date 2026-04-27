from typing import Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")


class Meta(BaseModel):
    request_id: str | None = None
    cursor: str | None = None
    total: int | None = None


class ApiResponse(BaseModel, Generic[T]):
    data: T | None = None
    meta: Meta = Meta()
    error: dict | None = None
    request_id: str | None = None


# Normalised error codes
class ErrorCode:
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    GPS_AGG_UNAVAILABLE = "GPS_AGG_UNAVAILABLE"
    AI_PROVIDER_UNAVAILABLE = "AI_PROVIDER_UNAVAILABLE"
    VOICE_SESSION_EXPIRED = "VOICE_SESSION_EXPIRED"
    SEGMENT_NOT_FOUND = "SEGMENT_NOT_FOUND"
    WEATHER_UNAVAILABLE = "WEATHER_UNAVAILABLE"
    EMAIL_NOT_CONFIRMED = "EMAIL_NOT_CONFIRMED"


ERROR_HTTP_MAP: dict[str, int] = {
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CONFLICT: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INTERNAL_ERROR: 500,
    ErrorCode.GPS_AGG_UNAVAILABLE: 503,
    ErrorCode.AI_PROVIDER_UNAVAILABLE: 503,
    ErrorCode.VOICE_SESSION_EXPIRED: 410,
    ErrorCode.SEGMENT_NOT_FOUND: 404,
    ErrorCode.WEATHER_UNAVAILABLE: 503,
    ErrorCode.EMAIL_NOT_CONFIRMED: 403,
}
