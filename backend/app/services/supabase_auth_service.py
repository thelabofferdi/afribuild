"""
Supabase Auth Service — vérification des JWT Supabase côté backend.

Supabase émet des JWT HS256 signés avec le JWT Secret du projet.
On vérifie le token et on upsert l'utilisateur dans notre table users.

Flow :
  Mobile → Supabase Auth (login/OTP/OAuth)
       → reçoit access_token Supabase
       → envoie access_token au backend dans Authorization: Bearer
  Backend → vérifie JWT via JWKS ou JWT Secret → retourne User local
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.user import User, UserRole

logger = logging.getLogger(__name__)

# Cache JWKS en mémoire (Supabase publie ses clés publiques)
_JWKS_CACHE: dict[str, Any] = {}
_JWKS_FETCHED_AT: float = 0.0
_JWKS_TTL = 300.0  # 5 minutes
_ALLOWED_AUTH_ROLES = {"authenticated", "service_role"}
_SUPPORTED_JWKS_ALGORITHMS = {"RS256", "ES256"}


def _supabase_base_url() -> str:
    base = str(settings.SUPABASE_URL or "").strip().rstrip("/")
    if not base:
        raise AppError(ErrorCode.UNAUTHORIZED, "SUPABASE_URL not configured")
    return base


def _supabase_issuer() -> str:
    return f"{_supabase_base_url()}/auth/v1"


def _supabase_audience() -> str:
    return str(settings.SUPABASE_JWT_AUDIENCE or "").strip()


def _supabase_headers(*, use_service_role: bool = False) -> dict[str, str]:
    if use_service_role:
        api_key = str(settings.SUPABASE_SERVICE_ROLE_KEY or "").strip()
        if not api_key:
            raise AppError(ErrorCode.UNAUTHORIZED, "SUPABASE_SERVICE_ROLE_KEY not configured")
    else:
        api_key = str(settings.SUPABASE_ANON_KEY or "").strip()
        if not api_key:
            raise AppError(ErrorCode.UNAUTHORIZED, "SUPABASE_ANON_KEY not configured")

    return {
        "apikey": api_key,
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _supabase_error_message(payload: Any) -> str:
    if isinstance(payload, dict):
        for key in ("error_description", "msg", "message", "error"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return "Supabase authentication request failed"


def _redirect_params(redirect_to: str | None) -> dict[str, str] | None:
    value = str(redirect_to or "").strip()
    if not value:
        return None
    return {"redirect_to": value}


async def _supabase_auth_request(
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    use_service_role: bool = False,
) -> dict[str, Any]:
    query = f"?{urlencode(params)}" if params else ""
    url = f"{_supabase_base_url()}{path}{query}"
    timeout = float(settings.SUPABASE_HTTP_TIMEOUT_SECONDS)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(
                method,
                url,
                headers=_supabase_headers(use_service_role=use_service_role),
                json=payload,
            )
    except Exception as exc:
        raise AppError(ErrorCode.UNAUTHORIZED, "Supabase auth provider unavailable") from exc

    content: Any
    try:
        content = resp.json() if resp.content else {}
    except Exception:
        content = {}

    if resp.status_code >= 400:
        message = _supabase_error_message(content)
        msg_lower = message.lower()
        if "not confirmed" in msg_lower or "email_not_confirmed" in msg_lower:
            raise AppError(ErrorCode.EMAIL_NOT_CONFIRMED, message)
        if resp.status_code in {401, 403}:
            raise AppError(ErrorCode.UNAUTHORIZED, message)
        if resp.status_code == 409 or "already" in msg_lower:
            raise AppError(ErrorCode.CONFLICT, message)
        raise AppError(ErrorCode.VALIDATION_ERROR, message)

    if not isinstance(content, dict):
        raise AppError(ErrorCode.UNAUTHORIZED, "Invalid Supabase auth response")
    return content


async def _fetch_supabase_jwks() -> dict[str, Any]:
    """Récupère les clés publiques JWKS de Supabase."""
    import time
    global _JWKS_CACHE, _JWKS_FETCHED_AT

    now = time.monotonic()
    if _JWKS_CACHE and (now - _JWKS_FETCHED_AT) < _JWKS_TTL:
        return _JWKS_CACHE

    jwks_url = f"{_supabase_issuer()}/.well-known/jwks.json"
    try:
        async with httpx.AsyncClient(timeout=float(settings.SUPABASE_HTTP_TIMEOUT_SECONDS)) as client:
            resp = await client.get(
                jwks_url,
                headers=_supabase_headers(),
            )
            resp.raise_for_status()
            _JWKS_CACHE = resp.json()
            _JWKS_FETCHED_AT = now
            return _JWKS_CACHE
    except Exception as exc:
        logger.warning("Failed to fetch Supabase JWKS: %s", exc)
        if _JWKS_CACHE:
            return _JWKS_CACHE
        raise AppError(ErrorCode.UNAUTHORIZED, "Auth provider unavailable") from exc


def _verify_jwt_hs256(token: str) -> dict[str, Any]:
    """Vérifie un JWT Supabase avec le JWT Secret (HS256)."""
    secret = settings.SUPABASE_JWT_SECRET
    if not secret:
        raise AppError(ErrorCode.UNAUTHORIZED, "SUPABASE_JWT_SECRET not configured")

    decode_kwargs: dict[str, Any] = {
        "algorithms": ["HS256"],
        "issuer": _supabase_issuer(),
    }
    audience = _supabase_audience()
    options = {"verify_aud": bool(audience)}
    if audience:
        decode_kwargs["audience"] = audience

    try:
        payload = jwt.decode(token, secret, options=options, **decode_kwargs)
        return payload
    except JWTError as exc:
        raise AppError(ErrorCode.UNAUTHORIZED, "Invalid Supabase token") from exc


async def _verify_jwt_with_jwks(token: str, algorithm: str) -> dict[str, Any]:
    """Vérifie un JWT Supabase avec JWKS (RS256/ES256)."""
    if algorithm not in _SUPPORTED_JWKS_ALGORITHMS:
        raise AppError(ErrorCode.UNAUTHORIZED, "Unsupported Supabase token algorithm")

    try:
        unverified = jwt.get_unverified_header(token)
        kid = unverified.get("kid")
    except JWTError as exc:
        raise AppError(ErrorCode.UNAUTHORIZED, "Malformed token") from exc

    jwks = await _fetch_supabase_jwks()
    keys = jwks.get("keys", [])
    key = next((k for k in keys if k.get("kid") == kid), None)

    if key is None and keys:
        key = keys[0]

    if key is None:
        raise AppError(ErrorCode.UNAUTHORIZED, "Unknown signing key")

    decode_kwargs: dict[str, Any] = {
        "algorithms": [algorithm],
        "issuer": _supabase_issuer(),
    }
    audience = _supabase_audience()
    options = {"verify_aud": bool(audience)}
    if audience:
        decode_kwargs["audience"] = audience

    try:
        payload = jwt.decode(token, key, options=options, **decode_kwargs)
        return payload
    except JWTError as exc:
        raise AppError(ErrorCode.UNAUTHORIZED, "Invalid Supabase token") from exc


async def verify_supabase_token(token: str) -> dict[str, Any]:
    """
    Vérifie un token Supabase.
    Essaie HS256 si le JWT secret est configuré, sinon RS256 via JWKS.
    """
    try:
        header = jwt.get_unverified_header(token)
    except JWTError as exc:
        raise AppError(ErrorCode.UNAUTHORIZED, "Malformed token") from exc

    algorithm = str(header.get("alg") or "").strip().upper()
    if algorithm == "HS256":
        claims = _verify_jwt_hs256(token)
    elif algorithm in _SUPPORTED_JWKS_ALGORITHMS:
        claims = await _verify_jwt_with_jwks(token, algorithm)
    elif settings.SUPABASE_JWT_SECRET:
        claims = _verify_jwt_hs256(token)
    else:
        claims = await _verify_jwt_with_jwks(token, "RS256")

    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise AppError(ErrorCode.UNAUTHORIZED, "Token missing sub claim")
    return claims


def _claims_from_supabase_user_data(data: dict[str, Any]) -> dict[str, Any]:
    supabase_uid = str(data.get("id") or "").strip()
    if not supabase_uid:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Missing Supabase user id")

    return {
        "sub": supabase_uid,
        "email": data.get("email"),
        "phone": data.get("phone"),
        "email_confirmed_at": data.get("email_confirmed_at"),
        "user_metadata": data.get("user_metadata") or {},
        "app_metadata": data.get("app_metadata") or {},
        "role": "authenticated",
    }


def _extract_session_payload(payload: dict[str, Any], *, required: bool) -> dict[str, Any] | None:
    if "access_token" in payload:
        return payload

    session = payload.get("session")
    if isinstance(session, dict) and "access_token" in session:
        return session

    if required:
        raise AppError(ErrorCode.UNAUTHORIZED, "Supabase auth response missing session")
    return None


def _extract_token_response(payload: dict[str, Any]) -> dict[str, Any]:
    access_token = str(payload.get("access_token") or "").strip()
    refresh_token = str(payload.get("refresh_token") or "").strip()
    token_type = str(payload.get("token_type") or "bearer").strip().lower() or "bearer"
    expires_in_raw = payload.get("expires_in")

    if not access_token or not refresh_token:
        raise AppError(ErrorCode.UNAUTHORIZED, "Supabase auth response missing tokens")
    try:
        expires_in = int(expires_in_raw)
    except Exception as exc:
        raise AppError(ErrorCode.UNAUTHORIZED, "Supabase auth response missing expires_in") from exc

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": token_type,
        "expires_in": expires_in,
    }


def _extract_user_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    user = payload.get("user")
    if isinstance(user, dict):
        return user
    return None


async def sign_up_with_supabase(*, email: str | None, phone: str | None, password: str) -> dict[str, Any]:
    request_payload: dict[str, Any] = {"password": password}
    if email:
        request_payload["email"] = email
    if phone:
        request_payload["phone"] = phone
    return await _supabase_auth_request(
        "POST",
        "/auth/v1/signup",
        params=_redirect_params(settings.SUPABASE_EMAIL_REDIRECT_TO),
        payload=request_payload,
    )


async def sign_in_with_supabase(*, email: str | None, phone: str | None, password: str) -> dict[str, Any]:
    request_payload: dict[str, Any] = {"password": password}
    if email:
        request_payload["email"] = email
    if phone:
        request_payload["phone"] = phone
    return await _supabase_auth_request(
        "POST",
        "/auth/v1/token",
        params={"grant_type": "password"},
        payload=request_payload,
    )


async def refresh_supabase_session(refresh_token: str) -> dict[str, Any]:
    return await _supabase_auth_request(
        "POST",
        "/auth/v1/token",
        params={"grant_type": "refresh_token"},
        payload={"refresh_token": refresh_token},
    )


async def request_supabase_password_reset(*, email: str) -> dict[str, Any]:
    normalized = str(email or "").strip().lower()
    if not normalized:
        raise AppError(ErrorCode.VALIDATION_ERROR, "email requis")
    return await _supabase_auth_request(
        "POST",
        "/auth/v1/recover",
        params=_redirect_params(settings.SUPABASE_PASSWORD_RESET_REDIRECT_TO),
        payload={"email": normalized},
    )


async def resend_supabase_signup_confirmation(*, email: str) -> dict[str, Any]:
    normalized = str(email or "").strip().lower()
    if not normalized:
        raise AppError(ErrorCode.VALIDATION_ERROR, "email requis")
    return await _supabase_auth_request(
        "POST",
        "/auth/v1/resend",
        params=_redirect_params(settings.SUPABASE_EMAIL_REDIRECT_TO),
        payload={"type": "signup", "email": normalized},
    )


async def sync_user_from_supabase_auth_payload(db: AsyncSession, payload: dict[str, Any]) -> User:
    session_payload = _extract_session_payload(payload, required=False)
    if session_payload is not None:
        token_data = _extract_token_response(session_payload)
        return await resolve_user_from_supabase_token(db, token_data["access_token"])

    user_payload = _extract_user_payload(payload)
    if user_payload is None:
        raise AppError(ErrorCode.UNAUTHORIZED, "Supabase auth response missing user")
    claims = _claims_from_supabase_user_data(user_payload)
    return await upsert_user_from_supabase(db, claims)


def token_response_from_supabase_payload(payload: dict[str, Any]) -> dict[str, Any]:
    session_payload = _extract_session_payload(payload, required=True)
    assert session_payload is not None
    return _extract_token_response(session_payload)


async def upsert_user_from_supabase(
    db: AsyncSession,
    claims: dict[str, Any],
) -> User:
    """
    Crée ou met à jour l'utilisateur local à partir des claims Supabase.

    Claims Supabase pertinents :
      - sub          → supabase user UUID (on le stocke dans clerk_user_id pour compat)
      - email        → email de l'utilisateur
      - phone        → téléphone (si auth phone)
      - email_confirmed_at → timestamp de confirmation
      - role         → role Supabase ("authenticated")
      - user_metadata → métadonnées custom (role afribuild, etc.)
    """
    supabase_uid = str(claims.get("sub", "")).strip()
    if not supabase_uid:
        raise AppError(ErrorCode.UNAUTHORIZED, "Token missing sub claim")

    email = str(claims.get("email", "")).strip() or None
    phone = str(claims.get("phone", "")).strip() or None
    email_confirmed_at = claims.get("email_confirmed_at")
    user_metadata = claims.get("user_metadata") or {}
    app_metadata = claims.get("app_metadata") or {}

    # Rôle depuis app_metadata (configurable dans Supabase dashboard)
    raw_role = str(app_metadata.get("role") or user_metadata.get("role") or "user").strip()
    try:
        role = UserRole(raw_role)
    except ValueError:
        role = UserRole.user

    # Chercher par supabase_uid d'abord (stocké dans clerk_user_id pour compat)
    stmt = select(User).where(User.clerk_user_id == supabase_uid)
    user = (await db.execute(stmt)).scalar_one_or_none()

    # Sinon chercher par email
    if user is None and email:
        stmt = select(User).where(User.email == email)
        user = (await db.execute(stmt)).scalar_one_or_none()

    now = datetime.now(timezone.utc)

    if user is None:
        # Créer l'utilisateur
        user = User(
            id=uuid.uuid4(),
            clerk_user_id=supabase_uid,  # stocke l'UUID Supabase
            email=email,
            phone=phone,
            hashed_password="!supabase-managed!",
            role=role,
            is_active=True,
            consent_given=True,
            email_verified_at=now if email_confirmed_at else None,
        )
        db.add(user)
    else:
        # Mettre à jour
        user.clerk_user_id = supabase_uid
        if email and not user.email:
            user.email = email
        if phone and not user.phone:
            user.phone = phone
        if email_confirmed_at and user.email_verified_at is None:
            user.email_verified_at = now
        if role != UserRole.user:
            user.role = role

    await db.commit()
    await db.refresh(user)
    return user


async def resolve_user_from_supabase_token(
    db: AsyncSession,
    token: str,
) -> User:
    """Point d'entrée principal : vérifie le token et retourne l'utilisateur local."""
    claims = await verify_supabase_token(token)

    # Vérifier que c'est bien un token "authenticated" Supabase
    token_role = str(claims.get("role") or "").strip()
    if token_role not in _ALLOWED_AUTH_ROLES:
        raise AppError(ErrorCode.UNAUTHORIZED, "Not an authenticated Supabase token")

    return await upsert_user_from_supabase(db, claims)
