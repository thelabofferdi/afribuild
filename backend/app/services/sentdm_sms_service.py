"""
SentDM SMS Service — Envoi SMS OTP pour authentification
https://sent.dm

Flow d'authentification:
1. User entre son numéro de téléphone
2. Backend génère OTP 6 chiffres
3. Envoi SMS via SentDM avec template
4. User entre OTP → Vérifié → Access token
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ErrorCode

logger = logging.getLogger(__name__)

SENTDM_API_BASE = "https://api.sent.dm/v1"
SENTDM_TIMEOUT_SECONDS = 10.0


def _get_api_key() -> str:
    """Récupère la clé API SentDM depuis les settings."""
    api_key = str(settings.SENTDM_API_KEY or "").strip()
    if not api_key:
        raise AppError(
            ErrorCode.INTERNAL_ERROR,
            "SentDM API key not configured (SENTDM_API_KEY)",
        )
    return api_key


def _get_template_id() -> str:
    """Récupère l'ID du template SMS OTP depuis les settings."""
    template_id = str(settings.SENTDM_OTP_TEMPLATE_ID or "").strip()
    if not template_id:
        raise AppError(
            ErrorCode.INTERNAL_ERROR,
            "SentDM OTP template ID not configured (SENTDM_OTP_TEMPLATE_ID)",
        )
    return template_id


async def send_otp_sms(phone: str, otp_code: str) -> dict[str, Any]:
    """
    Envoie un SMS OTP via SentDM.

    Args:
        phone: Numéro de téléphone au format international (+229...)
        otp_code: Code OTP à 6 chiffres (ex: "123456")

    Returns:
        dict: Réponse de l'API SentDM

    Raises:
        AppError: Si l'envoi échoue
    """
    api_key = _get_api_key()
    template_id = _get_template_id()

    # Normaliser le numéro (retirer espaces, vérifier format)
    normalized_phone = phone.strip().replace(" ", "")
    if not normalized_phone.startswith("+"):
        # Ajouter +229 par défaut si c'est un numéro Béninois
        if len(normalized_phone) == 8:
            normalized_phone = f"+229{normalized_phone}"
        else:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "Phone number must start with + or be 8 digits (Benin)",
            )

    # Construire la requête SentDM
    payload = {
        "channel": ["sent"],  # Canal SMS de SentDM
        "template": {
            "id": template_id,
            "parameters": {
                "var_1": otp_code,  # Variable du template pour le code OTP
            },
        },
        "to": [normalized_phone],
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    logger.info(f"Sending OTP SMS to {normalized_phone[:8]}... via SentDM")

    try:
        async with httpx.AsyncClient(timeout=SENTDM_TIMEOUT_SECONDS) as client:
            response = await client.post(
                f"{SENTDM_API_BASE}/messages/send",
                json=payload,
                headers=headers,
            )

            # Log pour debug
            logger.info(
                f"SentDM API response: status={response.status_code} "
                f"body={response.text[:200]}"
            )

            if response.status_code == 200:
                response_data = response.json()
                logger.info(f"SMS OTP sent successfully to {normalized_phone[:8]}...")
                return response_data

            # Erreur SentDM
            error_body = response.text
            logger.error(
                f"SentDM API error: status={response.status_code} body={error_body}"
            )

            # Messages d'erreur user-friendly
            if response.status_code == 401:
                raise AppError(
                    ErrorCode.INTERNAL_ERROR,
                    "SMS service authentication failed",
                )
            elif response.status_code == 400:
                raise AppError(
                    ErrorCode.VALIDATION_ERROR,
                    "Invalid phone number format",
                )
            elif response.status_code == 429:
                raise AppError(
                    ErrorCode.RATE_LIMITED,
                    "Too many SMS sent, please try again later",
                )
            else:
                raise AppError(
                    ErrorCode.INTERNAL_ERROR,
                    "SMS service temporarily unavailable",
                )

    except httpx.TimeoutException:
        logger.error("SentDM API timeout")
        raise AppError(
            ErrorCode.INTERNAL_ERROR,
            "SMS service timeout, please try again",
        )
    except httpx.RequestError as e:
        logger.error(f"SentDM API request error: {e}")
        raise AppError(
            ErrorCode.INTERNAL_ERROR,
            "SMS service unavailable",
        )


async def send_login_otp(phone: str, otp_code: str) -> bool:
    """
    Envoie un OTP pour login par SMS.

    Args:
        phone: Numéro de téléphone
        otp_code: Code OTP 6 chiffres

    Returns:
        bool: True si envoyé avec succès
    """
    await send_otp_sms(phone, otp_code)
    return True


async def send_signup_otp(phone: str, otp_code: str) -> bool:
    """
    Envoie un OTP pour signup par SMS.

    Args:
        phone: Numéro de téléphone
        otp_code: Code OTP 6 chiffres

    Returns:
        bool: True si envoyé avec succès
    """
    await send_otp_sms(phone, otp_code)
    return True
