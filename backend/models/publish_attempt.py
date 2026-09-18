"""Durable provider-attempt records for replay-safe publishing."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base
from backend.models.video_analysis import JSONB_SAFE


def _now() -> datetime:
    return datetime.now(UTC)


class PublishAttempt(Base):
    __tablename__ = "publish_attempts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('dispatching','running','succeeded','partial','failed','manual_required')",
            name="ck_publish_attempt_status",
        ),
        CheckConstraint(
            "entity_type IN ('social_post','reel')",
            name="ck_publish_attempt_entity_type",
        ),
        Index("ix_publish_attempts_entity", "entity_type", "entity_id"),
        Index("ix_publish_attempts_status", "status"),
        # Provider receipts are globally unique within a provider. NULL is
        # intentionally allowed for failed/manual attempts and is ignored by
        # normal SQL unique-index semantics.
        Index("ux_publish_attempts_provider_external_id", "provider", "external_id", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    entity_type: Mapped[str] = mapped_column(String(24), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(180), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(24), default="dispatching", nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64))
    external_id: Mapped[str | None] = mapped_column(String(255))
    request_metadata: Mapped[dict] = mapped_column(JSONB_SAFE, default=dict, nullable=False)
    response_metadata: Mapped[dict] = mapped_column(JSONB_SAFE, default=dict, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
