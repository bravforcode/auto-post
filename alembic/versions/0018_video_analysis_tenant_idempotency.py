"""Scope video-analysis idempotency keys by tenant."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0018_video_analysis_tenant_idempotency"
down_revision = "0017_publish_external_id_uniqueness"
branch_labels = None
depends_on = None


LEGACY_INDEX = "ix_video_analysis_jobs_idempotency_key"
TENANT_INDEX = "ux_video_analysis_jobs_tenant_idempotency"
SINGLE_INDEX = "ux_video_analysis_jobs_single_idempotency"


def _indexes() -> set[str]:
    bind = op.get_bind()
    if "video_analysis_jobs" not in set(sa.inspect(bind).get_table_names()):
        return set()
    return {item["name"] for item in sa.inspect(bind).get_indexes("video_analysis_jobs")}


def upgrade() -> None:
    if not _indexes() and "video_analysis_jobs" not in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    indexes = _indexes()
    if LEGACY_INDEX in indexes:
        op.drop_index(LEGACY_INDEX, table_name="video_analysis_jobs")
    if TENANT_INDEX not in indexes:
        op.create_index(
            TENANT_INDEX,
            "video_analysis_jobs",
            ["tenant_id", "idempotency_key"],
            unique=True,
        )
    # Single-tenant rows deliberately retain one nullable-tenant namespace.
    # PostgreSQL and SQLite both support this partial unique index.
    if SINGLE_INDEX not in indexes:
        op.create_index(
            SINGLE_INDEX,
            "video_analysis_jobs",
            ["idempotency_key"],
            unique=True,
            postgresql_where=sa.text("tenant_id IS NULL AND idempotency_key IS NOT NULL"),
            sqlite_where=sa.text("tenant_id IS NULL AND idempotency_key IS NOT NULL"),
        )


def downgrade() -> None:
    indexes = _indexes()
    if SINGLE_INDEX in indexes:
        op.drop_index(SINGLE_INDEX, table_name="video_analysis_jobs")
    if TENANT_INDEX in indexes:
        op.drop_index(TENANT_INDEX, table_name="video_analysis_jobs")
    if LEGACY_INDEX not in indexes:
        op.create_index(
            LEGACY_INDEX,
            "video_analysis_jobs",
            ["idempotency_key"],
            unique=True,
        )
