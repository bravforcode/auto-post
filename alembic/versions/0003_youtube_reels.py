"""YouTube publish scope: reels_queue.youtube_video_id.

Additive-only; safe on fresh installs and existing DBs.

Revision ID: 0003_youtube_reels
Revises: 0002_social_reels_audit
Create Date: 2026-08-26
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_youtube_reels"
down_revision: Union[str, None] = "0002_social_reels_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "reels_queue" not in insp.get_table_names():
        return  # 0002 creates it with the column already (model-driven)
    cols = {c["name"] for c in insp.get_columns("reels_queue")}
    if "youtube_video_id" not in cols:
        op.add_column("reels_queue", sa.Column("youtube_video_id", sa.String(100), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "reels_queue" not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns("reels_queue")}
    if "youtube_video_id" in cols:
        op.drop_column("reels_queue", "youtube_video_id")
