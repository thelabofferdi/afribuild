"""
Service d'envoi d'email — SMTP async avec fallback console en dev.

En dev (SMTP_HOST vide) : le code OTP est loggé dans la console avec un
encadré bien visible, jamais envoyé. En prod : envoi SMTP via aiosmtplib.
"""
from __future__ import annotations

import logging
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.core.config import settings

logger = logging.getLogger(__name__)


def _is_smtp_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_USER)


async def send_otp_email(to_email: str, code: str, otp_type: str) -> None:
    """Envoie un email OTP. En dev sans SMTP configuré, logue en console."""
    subject, body_text, body_html = _build_otp_content(to_email, code, otp_type)

    if not _is_smtp_configured():
        _log_dev_otp(to_email, code, otp_type)
        return

    await _send_smtp(to_email, subject, body_text, body_html)


async def send_otp_sms(to_phone: str, code: str, otp_type: str) -> None:
    """Envoi SMS — pour l'instant logue toujours (à brancher sur un provider SMS)."""
    label = _otp_label(otp_type)
    logger.info(
        "\n╔══════════════════════════════════════╗\n"
        "║         CODE OTP SMS (DEV)           ║\n"
        "║  Destinataire : %-20s  ║\n"
        "║  Type         : %-20s  ║\n"
        "║  Code         : %-20s  ║\n"
        "╚══════════════════════════════════════╝",
        to_phone, label, code,
    )


def _otp_label(otp_type: str) -> str:
    return {
        "email_verify": "Vérification email",
        "phone_verify": "Vérification téléphone",
        "password_reset": "Réinitialisation mot de passe",
    }.get(otp_type, "Confirmation")


def _build_otp_content(to_email: str, code: str, otp_type: str) -> tuple[str, str, str]:
    label = _otp_label(otp_type)
    ttl_min = settings.OTP_TTL_SECONDS // 60

    subject = f"AfiBuild — Votre code {label} : {code}"

    body_text = (
        f"Bonjour,\n\n"
        f"Votre code de {label} AfiBuild est :\n\n"
        f"    {code}\n\n"
        f"Ce code est valable {ttl_min} minutes.\n"
        f"Si vous n'avez pas demandé ce code, ignorez cet email.\n\n"
        f"L'équipe AfiBuild"
    )

    body_html = f"""
<!DOCTYPE html>
<html lang="fr">
<body style="font-family: Arial, sans-serif; max-width: 480px; margin: 0 auto; padding: 24px;">
  <h2 style="color: #1a1a1a;">AfiBuild</h2>
  <p>Votre code de <strong>{label}</strong> :</p>
  <div style="background: #f4f4f4; border-radius: 8px; padding: 24px; text-align: center; margin: 24px 0;">
    <span style="font-size: 36px; font-weight: bold; letter-spacing: 8px; color: #e65c00;">{code}</span>
  </div>
  <p style="color: #666; font-size: 14px;">
    Ce code est valable <strong>{ttl_min} minutes</strong>.<br>
    Si vous n'avez pas demandé ce code, ignorez cet email.
  </p>
  <hr style="border: none; border-top: 1px solid #eee; margin: 24px 0;">
  <p style="color: #999; font-size: 12px;">L'équipe AfiBuild — Cotonou, Bénin</p>
</body>
</html>
"""
    return subject, body_text, body_html


def _log_dev_otp(to_email: str, code: str, otp_type: str) -> None:
    label = _otp_label(otp_type)
    logger.warning(
        "\n╔══════════════════════════════════════════╗\n"
        "║       CODE OTP (DEV — pas d'envoi)       ║\n"
        "║  Destinataire : %-24s  ║\n"
        "║  Type         : %-24s  ║\n"
        "║  Code         : %-24s  ║\n"
        "║  (configurer SMTP_HOST pour l'envoi)     ║\n"
        "╚══════════════════════════════════════════╝",
        to_email, label, code,
    )


async def _send_smtp(to_email: str, subject: str, body_text: str, body_html: str) -> None:
    try:
        import aiosmtplib  # noqa: PLC0415
    except ImportError:
        logger.error("aiosmtplib not installed — pip install aiosmtplib. Falling back to log.")
        logger.warning("OTP for %s would have been sent: subject=%s", to_email, subject)
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to_email
    msg.attach(MIMEText(body_text, "plain", "utf-8"))
    msg.attach(MIMEText(body_html, "html", "utf-8"))

    try:
        await aiosmtplib.send(
            msg,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER,
            password=settings.SMTP_PASSWORD,
            use_tls=settings.SMTP_TLS,
        )
        logger.info("OTP email sent to %s", to_email)
    except Exception as exc:
        logger.error("SMTP send failed to %s: %s", to_email, exc)
        raise
