"""
Service OTP — génération, stockage Redis et vérification des codes à usage unique.

Clés Redis utilisées :
  otp:code:{type}:{identifier}      — le code hashé + timestamp d'émission
  otp:attempts:{type}:{identifier}  — compteur de tentatives de vérification
  otp:cooldown:{type}:{identifier}  — verrou anti-spam resend
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import time
from contextlib import suppress
from typing import Literal

from redis.asyncio import from_url
from redis.exceptions import RedisError

from app.core.config import settings

logger = logging.getLogger(__name__)

OtpType = Literal["email_verify", "phone_verify", "phone_login", "password_reset"]


def _redis():
    return from_url(settings.REDIS_URL, decode_responses=True)


def _code_key(otp_type: OtpType, identifier: str) -> str:
    return f"otp:code:{otp_type}:{identifier}"


def _attempts_key(otp_type: OtpType, identifier: str) -> str:
    return f"otp:attempts:{otp_type}:{identifier}"


def _cooldown_key(otp_type: OtpType, identifier: str) -> str:
    return f"otp:cooldown:{otp_type}:{identifier}"


def _hash_code(code: str) -> str:
    """Stocke le hash du code, jamais le code en clair."""
    return hashlib.sha256(code.encode()).hexdigest()


def generate_otp() -> str:
    """Génère un code numérique à OTP_LENGTH chiffres, cryptographiquement sûr."""
    length = settings.OTP_LENGTH
    upper = 10 ** length
    return str(secrets.randbelow(upper)).zfill(length)


async def send_otp(otp_type: OtpType, identifier: str) -> dict:
    """
    Génère et stocke un code OTP pour l'identifiant donné.
    Retourne {"sent": True, "cooldown_remaining": 0} ou
             {"sent": False, "cooldown_remaining": N} si en cooldown.
    """
    redis = _redis()
    try:
        # Vérifier le cooldown anti-spam
        cooldown_ttl = await redis.ttl(_cooldown_key(otp_type, identifier))
        if cooldown_ttl > 0:
            return {"sent": False, "cooldown_remaining": cooldown_ttl}

        code = generate_otp()
        hashed = _hash_code(code)
        issued_at = int(time.time())

        # Stocker le hash + timestamp
        await redis.setex(
            _code_key(otp_type, identifier),
            settings.OTP_TTL_SECONDS,
            f"{hashed}:{issued_at}",
        )
        # Réinitialiser le compteur de tentatives
        await redis.delete(_attempts_key(otp_type, identifier))
        # Poser le cooldown resend
        await redis.setex(_cooldown_key(otp_type, identifier), settings.OTP_RESEND_COOLDOWN_SECONDS, "1")

        return {"sent": True, "cooldown_remaining": 0, "_code": code}  # _code retiré avant envoi au client

    except RedisError as exc:
        logger.error("OTP Redis error in send_otp: %s", exc)
        raise
    finally:
        with suppress(Exception):
            await redis.aclose()


async def verify_otp(otp_type: OtpType, identifier: str, code: str) -> bool:
    """
    Vérifie un code OTP.
    Retourne True si valide (et consomme le code).
    Retourne False si invalide ou expiré.
    Lève une ValueError si trop de tentatives échouées.
    """
    redis = _redis()
    try:
        stored = await redis.get(_code_key(otp_type, identifier))
        if not stored:
            return False  # expiré ou jamais émis

        # Incrémenter les tentatives avant la vérification (brute-force proof)
        attempts = int(await redis.incr(_attempts_key(otp_type, identifier)))
        await redis.expire(_attempts_key(otp_type, identifier), settings.OTP_TTL_SECONDS)

        if attempts > settings.OTP_MAX_ATTEMPTS:
            # Invalider le code immédiatement
            await redis.delete(_code_key(otp_type, identifier))
            raise ValueError("too_many_attempts")

        stored_hash, _ = stored.split(":", 1)
        if _hash_code(code.strip()) != stored_hash:
            return False

        # Code valide — consommer (usage unique)
        await redis.delete(_code_key(otp_type, identifier))
        await redis.delete(_attempts_key(otp_type, identifier))
        return True

    except ValueError:
        raise
    except RedisError as exc:
        logger.error("OTP Redis error in verify_otp: %s", exc)
        raise
    finally:
        with suppress(Exception):
            await redis.aclose()
