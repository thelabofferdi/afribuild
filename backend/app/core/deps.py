from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.db.session import get_db
from app.models.user import User, UserRole
from app.services.auth_identity_service import auth_provider_mode, resolve_user_from_access_token

bearer = HTTPBearer()
optional_bearer = HTTPBearer(auto_error=False)


async def _resolve_user(db: AsyncSession, token: str) -> User:
    """Dispatcher : Supabase si AUTH_PROVIDER=supabase, sinon local/hybrid."""
    if auth_provider_mode() == "supabase":
        from app.services.supabase_auth_service import resolve_user_from_supabase_token  # noqa: PLC0415
        return await resolve_user_from_supabase_token(db, token)
    return await resolve_user_from_access_token(db, token)


async def resolve_user_from_token(db: AsyncSession, token: str) -> User:
    return await _resolve_user(db, token)


async def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    return await _resolve_user(db, creds.credentials)


async def get_optional_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(optional_bearer),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    if creds is None:
        return None
    return await _resolve_user(db, creds.credentials)


def require_role(*roles: UserRole):
    async def _check(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise AppError(ErrorCode.FORBIDDEN, "Insufficient permissions")
        return user
    return _check
