"""PDPA (Thailand Personal Data Protection Act) compliance.

Required for any system collecting user data in Thailand.
Penalties: up to 5M THB fines + 1 year imprisonment.

User rights:
- Right to consent (opt-in, not opt-out, for sensitive data)
- Right to access (export their data)
- Right to deletion (anonymize, not just delete)
- Right to portability (machine-readable format)
"""
from __future__ import annotations
import logging
from datetime import datetime, UTC
from sqlalchemy import text

logger = logging.getLogger(__name__)

CONSENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS user_consents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id VARCHAR(100) NOT NULL,
    purpose VARCHAR(100) NOT NULL,
    granted BOOLEAN NOT NULL,
    granted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    ip_address VARCHAR(45),
    user_agent TEXT,
    UNIQUE(user_id, purpose)
)
"""


def record_consent(*, user_id: str, purpose: str, granted: bool, ip_address: str = "", user_agent: str = "", db) -> None:
    """Record a user's consent decision. Idempotent per (user_id, purpose)."""
    with db.begin() if hasattr(db, "begin") else _NullCtx():
        db.execute(
            text("""
                INSERT INTO user_consents (user_id, purpose, granted, ip_address, user_agent)
                VALUES (:u, :p, :g, :ip, :ua)
                ON CONFLICT(user_id, purpose) DO UPDATE SET
                    granted = :g, granted_at = :now, ip_address = :ip, user_agent = :ua
            """),
            {
                "u": user_id, "p": purpose, "g": granted,
                "ip": ip_address, "ua": user_agent,
                "now": datetime.now(UTC),
            },
        )
        if hasattr(db, "commit"):
            db.commit()
    logger.info("pdpa_consent user=%s purpose=%s granted=%s", user_id, purpose, granted)


def export_user_data(*, user_id: str, db) -> dict:
    """Export all data we have on this user. JSON-serializable."""
    out: dict = {"user_id": user_id, "exported_at": datetime.now(UTC).isoformat()}
    # Funnel events
    try:
        rows = db.execute(
            text("SELECT id, event_type, metadata_json, created_at FROM funnel_events WHERE metadata_json LIKE :u"),
            {"u": f"%{user_id}%"},
        ).fetchall()
        out["funnel_events"] = [dict(r._mapping) for r in rows]
    except Exception as exc:
        logger.warning("pdpa_export_funnel_failed err=%s", exc)
        out["funnel_events"] = []
    # Consents
    try:
        rows = db.execute(
            text("SELECT purpose, granted, granted_at FROM user_consents WHERE user_id = :u"),
            {"u": user_id},
        ).fetchall()
        out["consents"] = [dict(r._mapping) for r in rows]
    except Exception as exc:
        out["consents"] = []
    return out


def delete_user_data(*, user_id: str, db) -> int:
    """Anonymize user data. Returns count of rows affected.

    We do NOT hard-delete — analytics aggregates depend on historical rows.
    Instead: replace PII with hashed/anonymized values.
    """
    from backend.app.compliance.disclosure import anonymize_id
    anon = anonymize_id(user_id)
    affected = 0
    # Anonymize funnel events
    try:
        r = db.execute(
            text("UPDATE funnel_events SET metadata_json = REPLACE(metadata_json, :u, :a) WHERE metadata_json LIKE :u"),
            {"u": user_id, "a": anon},
        )
        affected += r.rowcount or 0
    except Exception as exc:
        logger.warning("pdpa_delete_funnel_failed err=%s", exc)
    # Delete consents
    try:
        r = db.execute(
            text("DELETE FROM user_consents WHERE user_id = :u"),
            {"u": user_id},
        )
        affected += r.rowcount or 0
    except Exception as exc:
        logger.warning("pdpa_delete_consent_failed err=%s", exc)
    if hasattr(db, "commit"):
        db.commit()
    logger.info("pdpa_delete user=%s anon=%s affected=%d", user_id, anon, affected)
    return affected


class _NullCtx:
    """No-op context manager for sessions without .begin()."""
    def __enter__(self): return self
    def __exit__(self, *a): return False
