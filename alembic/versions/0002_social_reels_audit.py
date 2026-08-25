"""social_posts, reels_queue, approval_audit_log + scheduled_at (spec §2.2).

Applies cleanly to BOTH fresh installs and existing graxia os/Supabase DBs
(only touches new objects + one additive column).

Revision ID: 0002_social_reels_audit
Revises: 0001_content_engine_core
Create Date: 2026-08-25
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_social_reels_audit"
down_revision: Union[str, None] = "0001_content_engine_core"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLES = ("social_posts", "reels_queue", "approval_audit_log")


def upgrade() -> None:
    from backend.app.database import Base

    bind = op.get_bind()
    Base.metadata.create_all(
        bind, tables=[Base.metadata.tables[t] for t in _TABLES], checkfirst=True
    )
    # additive columns on the legacy table
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("content_articles")}
    if "scheduled_at" not in cols:
        op.add_column("content_articles", sa.Column("scheduled_at", sa.DateTime(), nullable=True))
    rcols = {c["name"] for c in insp.get_columns("reels_queue")} if "reels_queue" in insp.get_table_names() else set()
    if "tiktok_publish_id" not in rcols:
        op.add_column("reels_queue", sa.Column("tiktok_publish_id", sa.String(100), nullable=True))


def downgrade() -> None:
    from backend.app.database import Base

    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("content_articles")}
    if "scheduled_at" in cols:
        op.drop_column("content_articles", "scheduled_at")
    Base.metadata.drop_all(bind, tables=[Base.metadata.tables[t] for t in reversed(_TABLES)])
