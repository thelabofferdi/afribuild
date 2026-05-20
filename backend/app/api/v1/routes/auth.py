import uuid
from contextlib import suppress
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import APIRouter, Depends, Request
from redis.asyncio import from_url
from redis.exceptions import RedisError
from pydantic import BaseModel

from app.core.config import settings
from app.core.limiter import limiter
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    AuthCapabilitiesResponse,
    AuthEmailConfirmationCapabilities,
    AuthPasswordResetCapabilities,
    AuthTokenCapabilities,
    RegisterRequest,
    LoginRequest,
    TokenResponse,
    RefreshRequest,
    UserOut,
    SendOtpRequest,
    VerifyOtpRequest,
    ResetPasswordRequest,
)
from app.core.security import hash_password, verify_password, create_access_token, create_refresh_token, decode_token
from app.core.exceptions import AppError
from app.core.responses import ErrorCode, ApiResponse
from app.core.deps import get_current_user
from app.core.observability import incr_auth_redis_error
from app.services.auth_identity_service import (
    auth_provider_mode,
    local_auth_enabled,
)
from app.services.supabase_auth_service import (
    refresh_supabase_session,
    request_supabase_password_reset,
    resend_supabase_signup_confirmation,
    sign_in_with_supabase,
    sign_up_with_supabase,
    sync_user_from_supabase_auth_payload,
    token_response_from_supabase_payload,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _require_local_auth_enabled() -> None:
    if not local_auth_enabled():
        raise AppError(ErrorCode.FORBIDDEN, "Local auth is disabled")


def _normalize_identifier(email: str | None, phone: str | None) -> str:
    if email:
        return f"email:{email.strip().lower()}"
    if phone:
        return f"phone:{phone.strip()}"
    raise AppError(ErrorCode.VALIDATION_ERROR, "email or phone required")


def _attempts_key(identifier: str) -> str:
    return f"auth:failed_attempts:{identifier}"


def _redis_client():
    return from_url(settings.REDIS_URL, decode_responses=True)


def _raise_fail_closed(operation: str) -> None:
    incr_auth_redis_error(operation)
    raise AppError(ErrorCode.RATE_LIMITED, settings.AUTH_REDIS_FAIL_MESSAGE)


async def _get_failed_attempts(identifier: str) -> int:
    redis = _redis_client()
    try:
        value = await redis.get(_attempts_key(identifier))
        return int(value) if value is not None else 0
    except RedisError:
        _raise_fail_closed("get")
    finally:
        with suppress(Exception):
            await redis.aclose()


async def _increment_failed_attempts(identifier: str) -> int:
    redis = _redis_client()
    try:
        key = _attempts_key(identifier)
        attempts = int(await redis.incr(key))
        ttl = int(await redis.ttl(key))
        if ttl <= 0:
            await redis.expire(key, settings.AUTH_FAILED_ATTEMPTS_TTL_SECONDS)
        return attempts
    except RedisError:
        _raise_fail_closed("incr")
    finally:
        with suppress(Exception):
            await redis.aclose()


async def _reset_failed_attempts(identifier: str, fail_closed: bool = False) -> None:
    redis = _redis_client()
    try:
        await redis.delete(_attempts_key(identifier))
    except RedisError:
        if fail_closed:
            _raise_fail_closed("delete")
        incr_auth_redis_error("delete")
        return None
    finally:
        with suppress(Exception):
            await redis.aclose()


@router.get("/capabilities", response_model=ApiResponse[AuthCapabilitiesResponse])
async def auth_capabilities():
    mode = auth_provider_mode()
    is_supabase = mode == "supabase"
    return ApiResponse(data=AuthCapabilitiesResponse(
        provider=mode,
        local_auth_enabled=local_auth_enabled(),
        identifiers=["email", "phone"],
        password_login_enabled=True,
        registration_enabled=True,
        email_confirmation=AuthEmailConfirmationCapabilities(
            enabled=True,
            required_before_login=is_supabase,
            delivery="supabase_link" if is_supabase else "local_otp",
            resend_endpoint="/v1/auth/confirm-email/resend",
            verify_endpoint=None if is_supabase else "/v1/auth/otp/verify",
        ),
        password_reset=AuthPasswordResetCapabilities(
            enabled=True,
            delivery="supabase_link" if is_supabase else "local_otp",
            request_endpoint="/v1/auth/password-reset/request",
            complete_endpoint=None if is_supabase else "/v1/auth/password-reset",
        ),
        token=AuthTokenCapabilities(
            access_expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            refresh_expires_in_days=settings.REFRESH_TOKEN_EXPIRE_DAYS,
        ),
    ))


@router.post("/register", status_code=201, response_model=ApiResponse[UserOut])
@limiter.limit("10/minute")
async def register(request: Request, body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    _ = request
    if auth_provider_mode() == "supabase":
        payload = await sign_up_with_supabase(email=body.email, phone=body.phone, password=body.password)
        user = await sync_user_from_supabase_auth_payload(db, payload)
        if not user.consent_given:
            user.consent_given = body.consent
            await db.commit()
            await db.refresh(user)
        return ApiResponse(data=UserOut.model_validate(user))

    _require_local_auth_enabled()
    identifier = _normalize_identifier(body.email, body.phone)

    # uniqueness check
    stmt = select(User).where((User.email == body.email) if body.email else (User.phone == body.phone))
    if (await db.execute(stmt)).scalar_one_or_none():
        raise AppError(ErrorCode.CONFLICT, "Identifier already registered")

    user = User(
        id=uuid.uuid4(),
        email=body.email,
        phone=body.phone,
        hashed_password=hash_password(body.password),
        consent_given=body.consent,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    await _reset_failed_attempts(identifier)
    return ApiResponse(data=UserOut.model_validate(user))


@router.post("/login", response_model=ApiResponse[TokenResponse])
@limiter.limit("30/minute")
async def login(request: Request, body: LoginRequest, db: AsyncSession = Depends(get_db)):
    _ = request
    if auth_provider_mode() == "supabase":
        payload = await sign_in_with_supabase(email=body.email, phone=body.phone, password=body.password)
        user = await sync_user_from_supabase_auth_payload(db, payload)
        if not user.is_active:
            raise AppError(ErrorCode.UNAUTHORIZED, "User not found or inactive")
        token_payload = token_response_from_supabase_payload(payload)
        return ApiResponse(data=TokenResponse(**token_payload))

    _require_local_auth_enabled()
    identifier = _normalize_identifier(body.email, body.phone)
    attempts = await _get_failed_attempts(identifier)
    if attempts >= settings.AUTH_MAX_FAILED_ATTEMPTS:
        raise AppError(ErrorCode.RATE_LIMITED, "Too many failed attempts, try later")

    stmt = select(User).where(
        (User.email == body.email) if body.email else (User.phone == body.phone)
    )
    user: User | None = (await db.execute(stmt)).scalar_one_or_none()

    if not user or not verify_password(body.password, user.hashed_password):
        attempts = await _increment_failed_attempts(identifier)

        if attempts >= settings.AUTH_MAX_FAILED_ATTEMPTS:
            raise AppError(ErrorCode.RATE_LIMITED, "Too many failed attempts, try later")
        raise AppError(ErrorCode.UNAUTHORIZED, "Invalid credentials")

    await _reset_failed_attempts(identifier, fail_closed=True)
    return ApiResponse(data=TokenResponse(
        access_token=create_access_token(str(user.id), user.role.value),
        refresh_token=create_refresh_token(str(user.id)),
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    ))


@router.post("/refresh", response_model=ApiResponse[TokenResponse])
@limiter.limit("60/minute")
async def refresh(request: Request, body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    _ = request
    if auth_provider_mode() == "supabase":
        payload = await refresh_supabase_session(body.refresh_token)
        user = await sync_user_from_supabase_auth_payload(db, payload)
        if not user.is_active:
            raise AppError(ErrorCode.UNAUTHORIZED, "User not found or inactive")
        token_payload = token_response_from_supabase_payload(payload)
        return ApiResponse(data=TokenResponse(**token_payload))

    _require_local_auth_enabled()
    payload = decode_token(body.refresh_token)
    if payload.get("type") != "refresh":
        raise AppError(ErrorCode.UNAUTHORIZED, "Not a refresh token")
    user = await db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise AppError(ErrorCode.UNAUTHORIZED, "User not found")
    return ApiResponse(data=TokenResponse(
        access_token=create_access_token(str(user.id), user.role.value),
        refresh_token=create_refresh_token(str(user.id)),
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    ))


@router.get("/me", response_model=ApiResponse[UserOut])
async def me(user: User = Depends(get_current_user)):
    return ApiResponse(data=UserOut.model_validate(user))


class PasswordResetRequestIn(BaseModel):
    email: str


class EmailConfirmationResendRequestIn(BaseModel):
    email: str


@router.post("/confirm-email/resend", response_model=ApiResponse[dict])
@limiter.limit("5/minute")
async def resend_confirmation_email(request: Request, body: EmailConfirmationResendRequestIn, db: AsyncSession = Depends(get_db)):
    _ = request
    email = str(body.email or "").strip().lower()
    if not email:
        raise AppError(ErrorCode.VALIDATION_ERROR, "email requis")

    if auth_provider_mode() == "supabase":
        await resend_supabase_signup_confirmation(email=email)
        return ApiResponse(data={"sent": True, "channel": "email"})

    from app.services.otp_service import send_otp  # noqa: PLC0415
    from app.services.email_service import send_otp_email  # noqa: PLC0415

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user:
        return ApiResponse(data={"sent": True, "channel": "email", "cooldown_remaining": 0})

    try:
        result = await send_otp("email_verify", email)
    except Exception:
        raise AppError(ErrorCode.INTERNAL_ERROR, "Impossible d'envoyer le code, réessayez")

    if result.get("sent"):
        code = result.pop("_code", None)
        if code:
            try:
                await send_otp_email(email, code, "email_verify")
            except Exception:
                pass

    return ApiResponse(data={
        "sent": bool(result.get("sent")),
        "channel": "email",
        "cooldown_remaining": int(result.get("cooldown_remaining") or 0),
    })


@router.post("/password-reset/request", response_model=ApiResponse[dict])
@limiter.limit("5/minute")
async def password_reset_request(request: Request, body: PasswordResetRequestIn, db: AsyncSession = Depends(get_db)):
    _ = request
    email = str(body.email or "").strip().lower()
    if not email:
        raise AppError(ErrorCode.VALIDATION_ERROR, "email requis")

    if auth_provider_mode() == "supabase":
        await request_supabase_password_reset(email=email)
        return ApiResponse(data={"sent": True, "channel": "email"})

    from app.services.otp_service import send_otp  # noqa: PLC0415
    from app.services.email_service import send_otp_email  # noqa: PLC0415

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user:
        return ApiResponse(data={"sent": True, "channel": "email", "cooldown_remaining": 0})

    try:
        result = await send_otp("password_reset", email)
    except Exception:
        raise AppError(ErrorCode.INTERNAL_ERROR, "Impossible d'envoyer le code, réessayez")

    if result.get("sent"):
        code = result.pop("_code", None)
        if code:
            try:
                await send_otp_email(email, code, "password_reset")
            except Exception:
                pass

    return ApiResponse(data={
        "sent": bool(result.get("sent")),
        "channel": "email",
        "cooldown_remaining": int(result.get("cooldown_remaining") or 0),
    })


# ---------------------------------------------------------------------------
# OTP — envoi, vérification, réinitialisation mot de passe
# ---------------------------------------------------------------------------

@router.post("/otp/send", response_model=ApiResponse[dict])
@limiter.limit("5/minute")
async def otp_send(request: Request, body: SendOtpRequest, db: AsyncSession = Depends(get_db)):
    """
    Envoie un code OTP par email ou SMS.
    Utiliser otp_type='email_verify' après inscription,
    'password_reset' pour récupérer un compte.
    """
    from app.services.otp_service import send_otp  # noqa: PLC0415
    from app.services.email_service import send_otp_email, send_otp_sms  # noqa: PLC0415

    _ = request

    if auth_provider_mode() == "supabase":
        raise AppError(
            ErrorCode.FORBIDDEN,
            "OTP flow is disabled with Supabase auth. Use /v1/auth/password-reset/request.",
        )

    identifier = body.email or body.phone
    channel = "email" if body.email else "phone"

    # Vérifier que l'identifiant existe en base pour email_verify et password_reset
    if body.otp_type in ("email_verify", "password_reset"):
        stmt = select(User).where(
            (User.email == body.email) if body.email else (User.phone == body.phone)
        )
        user = (await db.execute(stmt)).scalar_one_or_none()
        if not user:
            # Réponse générique pour éviter l'enumeration
            return ApiResponse(data={"sent": True, "channel": channel, "cooldown_remaining": 0})

    try:
        result = await send_otp(body.otp_type, identifier)
    except Exception:
        raise AppError(ErrorCode.INTERNAL_ERROR, "Impossible d'envoyer le code, réessayez")

    if not result["sent"]:
        return ApiResponse(data={
            "sent": False,
            "channel": channel,
            "cooldown_remaining": result["cooldown_remaining"],
        })

    code = result.pop("_code")  # retirer le code du dict avant réponse client

    try:
        if channel == "email":
            await send_otp_email(body.email, code, body.otp_type)
        else:
            await send_otp_sms(body.phone, code, body.otp_type)
    except Exception:
        # Envoi échoué mais code en Redis — ne pas bloquer l'utilisateur
        # Le log dans email_service a déjà tracé l'erreur
        pass

    return ApiResponse(data={"sent": True, "channel": channel, "cooldown_remaining": 0})


@router.post("/otp/verify", response_model=ApiResponse[dict])
@limiter.limit("10/minute")
async def otp_verify(request: Request, body: VerifyOtpRequest, db: AsyncSession = Depends(get_db)):
    """
    Vérifie un code OTP. Si otp_type='email_verify' ou 'phone_verify',
    marque le compte comme vérifié et retourne un access token.
    """
    from app.services.otp_service import verify_otp  # noqa: PLC0415
    from datetime import timezone  # noqa: PLC0415

    _ = request

    if auth_provider_mode() == "supabase":
        raise AppError(
            ErrorCode.FORBIDDEN,
            "OTP verification is disabled with Supabase auth.",
        )

    identifier = body.email or body.phone

    try:
        valid = await verify_otp(body.otp_type, identifier, body.code)
    except ValueError as exc:
        if "too_many_attempts" in str(exc):
            raise AppError(ErrorCode.RATE_LIMITED, "Trop de tentatives, demandez un nouveau code")
        raise AppError(ErrorCode.INTERNAL_ERROR, "Erreur de vérification")

    if not valid:
        raise AppError(ErrorCode.UNAUTHORIZED, "Code invalide ou expiré")

    # Récupérer l'utilisateur
    stmt = select(User).where(
        (User.email == body.email) if body.email else (User.phone == body.phone)
    )
    user: User | None = (await db.execute(stmt)).scalar_one_or_none()
    if not user or not user.is_active:
        raise AppError(ErrorCode.NOT_FOUND, "Compte introuvable")

    now = datetime.now(timezone.utc)

    # Marquer vérifié selon le type
    if body.otp_type == "email_verify" and body.email:
        user.email_verified_at = now
        await db.commit()
        await db.refresh(user)
    elif body.otp_type == "phone_verify" and body.phone:
        user.phone_verified_at = now
        await db.commit()
        await db.refresh(user)

    # Émettre un token si c'est une vérification d'identité
    token = None
    if body.otp_type in ("email_verify", "phone_verify"):
        token = create_access_token(str(user.id), user.role.value)

    return ApiResponse(data={
        "verified": True,
        "otp_type": body.otp_type,
        "access_token": token,
        "user": UserOut.model_validate(user).model_dump(),
    })


@router.post("/password-reset", response_model=ApiResponse[dict])
@limiter.limit("5/minute")
async def password_reset(request: Request, body: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    """
    Réinitialise le mot de passe après vérification du code OTP.
    Flux : POST /otp/send (password_reset) → recevoir code → POST /password-reset
    """
    from app.services.otp_service import verify_otp  # noqa: PLC0415

    _ = request

    if auth_provider_mode() == "supabase":
        raise AppError(
            ErrorCode.FORBIDDEN,
            "Direct password reset is disabled with Supabase auth. Use email recovery flow.",
        )

    identifier = body.email or body.phone

    try:
        valid = await verify_otp("password_reset", identifier, body.code)
    except ValueError as exc:
        if "too_many_attempts" in str(exc):
            raise AppError(ErrorCode.RATE_LIMITED, "Trop de tentatives, demandez un nouveau code")
        raise AppError(ErrorCode.INTERNAL_ERROR, "Erreur de vérification")

    if not valid:
        raise AppError(ErrorCode.UNAUTHORIZED, "Code invalide ou expiré")

    stmt = select(User).where(
        (User.email == body.email) if body.email else (User.phone == body.phone)
    )
    user: User | None = (await db.execute(stmt)).scalar_one_or_none()
    if not user or not user.is_active:
        raise AppError(ErrorCode.NOT_FOUND, "Compte introuvable")

    user.hashed_password = hash_password(body.new_password)
    await db.commit()

    return ApiResponse(data={"reset": True, "message": "Mot de passe mis à jour avec succès"})


class DevPromoteRequest(BaseModel):
    role: Literal["moderator", "admin"] = "moderator"


@router.post("/dev/promote-self", response_model=ApiResponse[UserOut])
async def dev_promote_self(
    body: DevPromoteRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if settings.APP_ENV != "development":
        raise AppError(ErrorCode.FORBIDDEN, "Dev promotion disabled")

    user.role = body.role
    await db.commit()
    await db.refresh(user)
    return ApiResponse(data=UserOut.model_validate(user))
