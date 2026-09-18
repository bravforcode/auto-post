"""Durable social-video analysis job and evidence persistence."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base

JSONB_SAFE = JSONB().with_variant(JSON(), "sqlite")


def _now() -> datetime:
    return datetime.now(UTC)


class VideoAnalysisJob(Base):
    """Durable control-plane record; media itself stays with the worker/store."""

    __tablename__ = "video_analysis_jobs"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('fast','deep','forensic')",
            name="ck_video_analysis_mode",
        ),
        CheckConstraint(
            "status IN ('queued','running','completed','partial','failed','blocked_public_access','requires_user_action')",
            name="ck_video_analysis_status",
        ),
        CheckConstraint(
            "cleanup_status IN ('not_started','pending','confirmed','failed','not_applicable')",
            name="ck_video_analysis_cleanup_status",
        ),
        CheckConstraint(
            "human_review_status IN ('not_required','pending','approved','rejected')",
            name="ck_video_analysis_review_status",
        ),
        CheckConstraint(
            "analysis_review_status IN ('not_required','pending','approved','rejected')",
            name="ck_video_analysis_analysis_review_status",
        ),
        # A key is unique within a tenant.  ``tenant_id`` remains nullable for
        # documented single-tenant compatibility, where the database enforces
        # the same single namespace through the NULL row convention.
        Index(
            "ux_video_analysis_jobs_tenant_idempotency",
            "tenant_id",
            "idempotency_key",
            unique=True,
        ),
        # In single-tenant compatibility mode tenant_id is intentionally NULL.
        # Keep that legacy namespace unique without weakening the tenant-scoped
        # namespace used by multi-tenant jobs.
        Index(
            "ux_video_analysis_jobs_single_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where=text("tenant_id IS NULL AND idempotency_key IS NOT NULL"),
            sqlite_where=text("tenant_id IS NULL AND idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id: Mapped[str | None] = mapped_column(String(64), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="deep", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True, nullable=False)
    allow_cloud_media: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    save_media: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    options: Mapped[dict] = mapped_column(JSONB_SAFE, default=dict, nullable=False)
    result: Mapped[dict | None] = mapped_column(JSONB_SAFE, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text)
    worker_id: Mapped[str | None] = mapped_column(String(255))
    active_run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    lease_token: Mapped[str | None] = mapped_column(String(96))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    analysis_result_hash: Mapped[str | None] = mapped_column(String(64))
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"), nullable=False)
    cleanup_status: Mapped[str] = mapped_column(String(24), default="not_started", nullable=False)
    cleanup_error: Mapped[str | None] = mapped_column(Text)
    human_review_status: Mapped[str] = mapped_column(String(16), default="not_required", nullable=False)
    analysis_review_status: Mapped[str] = mapped_column(String(16), default="not_required", nullable=False)
    human_reviewed_by: Mapped[str | None] = mapped_column(String(255))
    human_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    analysis_reviewed_by: Mapped[str | None] = mapped_column(String(255))
    analysis_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
