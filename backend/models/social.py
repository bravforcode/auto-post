"""Social/Reels/Audit models — spec §2.2 "Add 3 tables + 1 column".

social_posts, reels_queue, approval_audit_log (+ content_articles.scheduled_at
added on the model in backend/models/content_engine.py).
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class SocialPost(Base):
    __tablename__ = "social_posts"
    __table_args__ = (
        CheckConstraint("channel IN ('facebook','tiktok')", name="ck_social_channel"),
        CheckConstraint(
            "status IN ('pending','draft','review','approved','published','failed','archived')",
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
    created_by: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ReelQueueItem(Base):
    __tablename__ = "reels_queue"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','uploading','ready','published','failed')",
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
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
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
