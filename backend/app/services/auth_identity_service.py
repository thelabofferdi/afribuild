from __future__ import annotations

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.core.security import decode_token
from app.db.session import AsyncSession
from app.models.user import User


def auth_provider_mode() -> str:
    mode = str(settings.AUTH_PROVIDER or "local").strip().lower()
    if mode not in {"local", "supabase"}:
        return "local"
    return mode


def local_auth_enabled() -> bool:
    return bool(settings.AUTH_LOCAL_ENABLED and auth_provider_mode() == "local")


async def resolve_user_from_access_token(db: AsyncSession, token: str) -> User:
    if not local_auth_enabled():
        raise AppError(ErrorCode.UNAUTHORIZED, "User not found or inactive")

    payload = decode_token(token)
    if payload.get("type") == "refresh":
        raise AppError(ErrorCode.UNAUTHORIZED, "Refresh token is not allowed")

    user = await db.get(User, str(payload.get("sub") or ""))
    if user is None or not user.is_active:
        raise AppError(ErrorCode.UNAUTHORIZED, "User not found or inactive")
    return user
