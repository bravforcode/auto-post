"""Social/Reels/Audit models — spec §2.2 "Add 3 tables + 1 column".

social_posts, reels_queue, approval_audit_log (+ content_articles.scheduled_at
added on the model in backend/models/content_engine.py).
"""
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class SocialPost(Base):
    __tablename__ = "social_posts"
    __table_args__ = (
        CheckConstraint("channel IN ('facebook','tiktok')", name="ck_social_channel"),
        CheckConstraint(
            "status IN ('pending','draft','review','approved','publishing','published','failed','manual_required','archived')",
            name="ck_social_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    site: Mapped[str] = mapped_column(String(20), default="site_a")
    tenant_id: Mapped[str | None] = mapped_column(String(64), index=True)
    channel: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta_post_id: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    analysis_job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    analysis_result_hash: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ReelQueueItem(Base):
    __tablename__ = "reels_queue"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','uploading','ready','published','partial','failed')",
            name="ck_reel_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id: Mapped[str | None] = mapped_column(String(64), index=True)
    clip_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    caption: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    public_url: Mapped[str | None] = mapped_column(String(1024))
    ig_media_id: Mapped[str | None] = mapped_column(String(100))
    fb_reel_id: Mapped[str | None] = mapped_column(String(100))
    tiktok_publish_id: Mapped[str | None] = mapped_column(String(100))
    youtube_video_id: Mapped[str | None] = mapped_column(String(100))
    analysis_job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)



class PilotUpload(Base):
    """A private YouTube pilot asset and its strictly bounded lifecycle.

    This intentionally lives beside, rather than inside, ``ReelQueueItem`` so
    ordinary reels can never be accidentally auto-approved or retention-deleted.
    The record is removed after successful cleanup; ``cleanup_failed`` records
    remain for retry and operator investigation.
    """

    __tablename__ = "pilot_uploads"
    __table_args__ = (
        CheckConstraint(
            "status IN ('created','approved','publishing','published_private',"
            "'cleanup_pending','deleted','cleanup_failed')",
            name="ck_pilot_upload_status",
        ),
        UniqueConstraint("reel_id", name="uq_pilot_upload_reel_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    reel_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    tenant_id: Mapped[str | None] = mapped_column(String(64), index=True)
    source_asset: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True)
    asset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    upload_day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    metadata_marker: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="created", index=True)
    youtube_video_id: Mapped[str | None] = mapped_column(String(100), index=True)
    publish_result: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cleanup_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ApprovalAuditLog(Base):
    __tablename__ = "approval_audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id: Mapped[str | None] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(30))   # article|social_post|reel
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(30))        # approve|reject|publish|schedule
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    actor_email: Mapped[str | None] = mapped_column(String(255))
    review_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
