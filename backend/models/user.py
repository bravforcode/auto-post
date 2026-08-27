"""Minimal User model — API only reads `.email` (audit: api/content_engine.py:198,217)."""
import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(20), default="viewer")
    # tenant_id is NULL for the implicit "default" tenant in single-tenant
    # deployments. In multi-tenant mode every user must have a non-null
    # tenant_id; the auth flow enforces that on token issuance.
    tenant_id: Mapped[str | None] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
