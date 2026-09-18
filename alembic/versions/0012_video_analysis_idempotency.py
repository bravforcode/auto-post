"""Add idempotency keys for durable video-analysis submissions."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0012_video_analysis_idempotency"
down_revision = "0011_funnel_and_stripe_events"
branch_labels = None
depends_on = None

TABLE = "video_analysis_jobs"
COLUMN = "idempotency_key"
INDEX = "ix_video_analysis_jobs_idempotency_key"


def _columns(bind) -> set[str]:
    inspector = sa.inspect(bind)
    return {item["name"] for item in inspector.get_columns(TABLE)} if TABLE in inspector.get_table_names() else set()


def _indexes(bind) -> set[str]:
    inspector = sa.inspect(bind)
    return {item["name"] for item in inspector.get_indexes(TABLE)} if TABLE in inspector.get_table_names() else set()


def upgrade() -> None:
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        return
    if COLUMN not in _columns(bind):
        op.add_column(TABLE, sa.Column(COLUMN, sa.String(length=128), nullable=True))
    if INDEX not in _indexes(bind):
        op.create_index(INDEX, TABLE, [COLUMN], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        return
    if INDEX in _indexes(bind):
        op.drop_index(INDEX, table_name=TABLE)
    if COLUMN in _columns(bind):
        op.drop_column(TABLE, COLUMN)
