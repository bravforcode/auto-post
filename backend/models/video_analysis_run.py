"""Immutable execution manifests and leases for video-analysis jobs."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base
from backend.models.video_analysis import JSONB_SAFE


def _now() -> datetime:
    return datetime.now(UTC)


class VideoAnalysisRun(Base):
    """One immutable attempt, protected by a short-lived worker lease."""

    __tablename__ = "video_analysis_runs"
    __table_args__ = (
        CheckConstraint(
            "stage_status IN ('pending','running','completed','failed','expired','cancelled')",
            name="ck_video_analysis_run_stage_status",
        ),
        Index("ix_video_analysis_runs_job_id", "job_id"),
        Index("ix_video_analysis_runs_lease_expires_at", "lease_expires_at"),
        Index("ux_video_analysis_runs_job_attempt", "job_id", "attempt", unique=True),
    )

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("video_analysis_jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_token: Mapped[str] = mapped_column(String(96), nullable=False, unique=True)
    claimed_by: Mapped[str] = mapped_column(String(255), nullable=False)
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), default="claim", nullable=False)
    stage_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    input_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    result_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    usage: Mapped[dict] = mapped_column(JSONB_SAFE, default=dict, nullable=False)
    telemetry: Mapped[dict] = mapped_column(JSONB_SAFE, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now, nullable=False)
