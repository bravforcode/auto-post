"""Add independent analysis review, result snapshots, and publish outbox."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0014_publish_attempts"
down_revision = "0013_video_analysis_runs"
branch_labels = None
depends_on = None

JOBS = "video_analysis_jobs"
POSTS = "social_posts"
ATTEMPTS = "publish_attempts"


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_columns(table)} if table in _tables(bind) else set()


def _indexes(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_indexes(table)} if table in _tables(bind) else set()


def upgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)
    if ATTEMPTS not in tables:
        op.create_table(
            ATTEMPTS,
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("entity_type", sa.String(length=24), nullable=False),
            sa.Column("entity_id", sa.String(length=36), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("idempotency_key", sa.String(length=180), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="dispatching"),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
            sa.Column("external_id", sa.String(length=255), nullable=True),
            sa.Column("request_metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("response_metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("error_code", sa.String(length=64), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "status IN ('dispatching','running','succeeded','partial','failed','manual_required')",
                name="ck_publish_attempt_status",
            ),
            sa.CheckConstraint(
                "entity_type IN ('social_post','reel')",
                name="ck_publish_attempt_entity_type",
            ),
        )
    if ATTEMPTS in _tables(bind):
        for name, columns, unique in (
            ("ux_publish_attempts_idempotency_key", ["idempotency_key"], True),
            ("ix_publish_attempts_entity", ["entity_type", "entity_id"], False),
            ("ix_publish_attempts_status", ["status"], False),
        ):
            if name not in _indexes(bind, ATTEMPTS):
                op.create_index(name, ATTEMPTS, columns, unique=unique)

    if JOBS in _tables(bind):
        existing = _columns(bind, JOBS)
        for name, column in (
            ("analysis_review_status", sa.String(16)),
            ("analysis_reviewed_by", sa.String(255)),
            ("analysis_reviewed_at", sa.DateTime(timezone=True)),
        ):
            if name not in existing:
                op.add_column(JOBS, sa.Column(name, column, nullable=True))
        if "analysis_review_status" in _columns(bind, JOBS):
            op.execute(
                sa.text(
                    f"UPDATE {JOBS} SET analysis_review_status='not_required' "
                    "WHERE analysis_review_status IS NULL"
                )
            )
        if "analysis_review_status" in _columns(bind, JOBS) and "analysis_review_status" not in _indexes(bind, JOBS):
            op.create_index("ix_video_analysis_jobs_analysis_review_status", JOBS, ["analysis_review_status"], unique=False)

    if POSTS in _tables(bind):
        if "analysis_result_hash" not in _columns(bind, POSTS):
            op.add_column(POSTS, sa.Column("analysis_result_hash", sa.String(64), nullable=True))
        if "ix_social_posts_analysis_result_hash" not in _indexes(bind, POSTS):
            op.create_index("ix_social_posts_analysis_result_hash", POSTS, ["analysis_result_hash"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    if POSTS in _tables(bind) and "analysis_result_hash" in _columns(bind, POSTS):
        if "ix_social_posts_analysis_result_hash" in _indexes(bind, POSTS):
            op.drop_index("ix_social_posts_analysis_result_hash", table_name=POSTS)
        op.drop_column(POSTS, "analysis_result_hash")
    if JOBS in _tables(bind):
        if "ix_video_analysis_jobs_analysis_review_status" in _indexes(bind, JOBS):
            op.drop_index("ix_video_analysis_jobs_analysis_review_status", table_name=JOBS)
        for name in ("analysis_reviewed_at", "analysis_reviewed_by", "analysis_review_status"):
            if name in _columns(bind, JOBS):
                op.drop_column(JOBS, name)
    if ATTEMPTS in _tables(bind):
        for name in (
            "ix_publish_attempts_status",
            "ix_publish_attempts_entity",
            "ux_publish_attempts_idempotency_key",
        ):
            if name in _indexes(bind, ATTEMPTS):
                op.drop_index(name, table_name=ATTEMPTS)
        op.drop_table(ATTEMPTS)
