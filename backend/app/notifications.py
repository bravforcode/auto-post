"""Small SMTP alert boundary used by pilot and operations jobs.

Alert delivery must never turn a successful private upload into a failed one,
but every delivery failure is logged loudly so monitoring can detect a broken
operator notification channel.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from backend.app.config import get_settings

logger = logging.getLogger(__name__)


def _recipients(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def smtp_configured() -> bool:
    settings = get_settings()
    return bool(settings.smtp_host and settings.smtp_from and _recipients(settings.smtp_to))


def send_alert(subject: str, body: str) -> bool:
    """Send a plaintext operator alert; return ``False`` instead of raising."""
    from backend.content_engine_service import redact_exception_detail, sanitize_audit_note

    settings = get_settings()
    recipients = _recipients(settings.smtp_to)
    if not (settings.smtp_host and settings.smtp_from and recipients):
        safe_subject = sanitize_audit_note(subject, max_length=160) or "alert"
        logger.warning("smtp_alert_skipped reason=not_configured subject=%r", safe_subject)
        return False

    safe_subject = sanitize_audit_note(subject, max_length=160) or "alert"
    safe_body = sanitize_audit_note(body, max_length=2000) or "alert delivery requested"
    message = EmailMessage()
    message["Subject"] = f"[Auto-Post] {safe_subject}"
    message["From"] = settings.smtp_from
    message["To"] = ", ".join(recipients)
    message.set_content(safe_body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as client:
            client.ehlo()
            if settings.smtp_use_tls:
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
            if settings.smtp_username:
                client.login(settings.smtp_username, settings.smtp_password)
            client.send_message(message)
    except Exception as exc:
        logger.error(
            "smtp_alert_failed subject=%r detail=%s",
            safe_subject,
            redact_exception_detail(exc),
        )
        return False
    logger.info("smtp_alert_sent subject=%r recipients=%d", safe_subject, len(recipients))
    return True


async def send_alert_async(subject: str, body: str) -> bool:
    """Avoid blocking the API/Celery event loop on a network SMTP exchange."""
    return await asyncio.to_thread(send_alert, subject, body)
