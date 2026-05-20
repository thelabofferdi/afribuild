"""
Auth Phone OTP Routes — Authentification par téléphone + SMS OTP
Flow: Phone → SMS OTP → Verify → Access Token
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.core.security import create_access_token, create_refresh_token
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import TokenResponse
from app.services.otp_service import send_otp, verify_otp
from app.services.sentdm_sms_service import send_login_otp, send_signup_otp
from pydantic import BaseModel

router = APIRouter(prefix="/auth/phone", tags=["auth-phone-otp"])


# ─── Schemas ──────────────────────────────────────────────────────────────────


class PhoneSendOtpRequest(BaseModel):
    """Demande d'envoi OTP par SMS."""

    phone: str  # Format: +229XXXXXXXX ou 8 chiffres (Bénin)


class PhoneVerifyOtpRequest(BaseModel):
    """Vérification OTP + Login/Signup."""

    phone: str
    otp: str  # Code 6 chiffres


class PhoneSendOtpResponse(BaseModel):
    """Réponse après envoi OTP."""

    phone: str
    sent: bool
    expires_in_seconds: int = 300  # 5 minutes


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _normalize_phone(phone: str) -> str:
    """
    Normalise le numéro de téléphone au format international.

    Examples:
        "97654321" → "+22997654321" (Bénin)
        "+22997654321" → "+22997654321"
    """
    normalized = phone.strip().replace(" ", "").replace("-", "")

    # Si 8 chiffres, ajouter indicatif Bénin +229
    if len(normalized) == 8 and normalized.isdigit():
        return f"+229{normalized}"

    # Si commence par +, valider format
    if normalized.startswith("+") and len(normalized) >= 10:
        return normalized

    raise AppError(
        ErrorCode.VALIDATION_ERROR,
        "Phone number must be 8 digits (Benin) or international format (+...)",
    )


async def _get_or_create_user(db: AsyncSession, phone: str) -> User:
    """
    Récupère ou crée un user par téléphone.

    Flow:
    - Si user existe → retourne user
    - Si user n'existe pas → crée user avec phone uniquement (pas d'email)
    """
    stmt = select(User).where(User.phone == phone)
    user = (await db.execute(stmt)).scalar_one_or_none()

    if user:
        # User existant
        if not user.is_active:
            raise AppError(ErrorCode.UNAUTHORIZED, "Account is disabled")
        return user

    # Créer nouveau user (signup automatique)
    user = User(
        id=uuid.uuid4(),
        phone=phone,
        email=None,  # Pas d'email avec auth phone
        hashed_password=None,  # Pas de password avec OTP
        consent_given=True,  # Implicite lors du signup par phone
        email_confirmed_at=None,
        phone_confirmed_at=datetime.now(timezone.utc),  # Confirmé après OTP
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


# ─── Endpoints ────────────────────────────────────────────────────────────────


@router.post("/send-otp", response_model=ApiResponse[PhoneSendOtpResponse])
@limiter.limit("5/minute")
async def phone_send_otp(
    request: Request,
    body: PhoneSendOtpRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Étape 1 : Envoie un OTP par SMS au numéro de téléphone.

    Flow:
    1. User entre son téléphone
    2. Backend génère OTP 6 chiffres
    3. Stocke OTP dans Redis (TTL 5 min)
    4. Envoie SMS via SentDM
    5. Retourne confirmation

    Note: Fonctionne pour login ET signup (pas besoin de compte existant)
    """
    phone = _normalize_phone(body.phone)

    # Générer et stocker OTP dans Redis
    otp_result = await send_otp("phone_login", phone)
    otp_code = otp_result.get("_code", "")  # _code contient le OTP en clair

    # Envoyer SMS via SentDM
    if settings.SENTDM_ENABLED:
        try:
            await send_login_otp(phone, otp_code)
        except AppError:
            # Si SentDM échoue, on raise l'erreur
            raise
        except Exception as e:
            # Erreur inattendue
            raise AppError(
                ErrorCode.INTERNAL_ERROR,
                f"Failed to send SMS: {str(e)}",
            )

    return ApiResponse(
        data=PhoneSendOtpResponse(
            phone=phone,
            sent=True,
            expires_in_seconds=300,
        )
    )


@router.post("/verify-otp", response_model=ApiResponse[TokenResponse])
@limiter.limit("10/minute")
async def phone_verify_otp(
    request: Request,
    body: PhoneVerifyOtpRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Étape 2 : Vérifie l'OTP et retourne les tokens d'authentification.

    Flow:
    1. User entre OTP reçu par SMS
    2. Backend vérifie OTP dans Redis
    3. Si valide → Récupère ou crée user
    4. Génère access_token + refresh_token
    5. Retourne tokens

    Note:
    - Si user n'existe pas → Signup automatique
    - Si user existe → Login
    - Pas de password requis (auth par OTP uniquement)
    """
    phone = _normalize_phone(body.phone)
    otp_code = body.otp.strip()

    # Vérifier OTP dans Redis
    is_valid = await verify_otp("phone_login", phone, otp_code)
    if not is_valid:
        raise AppError(
            ErrorCode.UNAUTHORIZED,
            "Invalid or expired OTP code",
        )

    # Get or create user
    user = await _get_or_create_user(db, phone)

    # Mettre à jour last_login
    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()

    # Générer tokens
    access_token = create_access_token({"sub": str(user.id), "type": "access"})
    refresh_token = create_refresh_token({"sub": str(user.id), "type": "refresh"})

    return ApiResponse(
        data=TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )
    )
