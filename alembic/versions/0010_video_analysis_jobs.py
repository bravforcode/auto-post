"""Add durable social-video analysis jobs and draft source links."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_video_analysis_jobs"
down_revision = "0009_youtube_private_pilot"
branch_labels = None
depends_on = None

TABLE = "video_analysis_jobs"


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_columns(table)}


def _indexes(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_indexes(table)} if table in _tables(bind) else set()


def upgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)
    if TABLE not in tables:
        op.create_table(
            TABLE,
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("tenant_id", sa.String(length=64), nullable=True),
            sa.Column("source_url", sa.Text(), nullable=False),
            sa.Column("mode", sa.String(length=16), nullable=False, server_default="deep"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
            sa.Column("allow_cloud_media", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("save_media", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("options", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("result", sa.JSON(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("worker_id", sa.String(length=255), nullable=True),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
            sa.Column("cleanup_status", sa.String(length=24), nullable=False, server_default="not_started"),
            sa.Column("cleanup_error", sa.Text(), nullable=True),
            sa.Column("human_review_status", sa.String(length=16), nullable=False, server_default="not_required"),
            sa.Column("human_reviewed_by", sa.String(length=255), nullable=True),
            sa.Column("human_reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(length=255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint("mode IN ('fast','deep','forensic')", name="ck_video_analysis_mode"),
            sa.CheckConstraint(
                "status IN ('queued','running','completed','partial','failed','blocked_public_access','requires_user_action')",
                name="ck_video_analysis_status",
            ),
            sa.CheckConstraint(
                "cleanup_status IN ('not_started','pending','confirmed','failed','not_applicable')",
                name="ck_video_analysis_cleanup_status",
            ),
            sa.CheckConstraint(
                "human_review_status IN ('not_required','pending','approved','rejected')",
                name="ck_video_analysis_review_status",
            ),
        )
    else:
        # Keep upgrades safe for a database that was created by development
        # create_all before Alembic was enabled.
        expected = {
            "tenant_id": sa.String(64),
            "source_url": sa.Text(),
            "mode": sa.String(16),
            "status": sa.String(32),
            "allow_cloud_media": sa.Boolean(),
            "save_media": sa.Boolean(),
            "options": sa.JSON(),
            "result": sa.JSON(),
            "error_message": sa.Text(),
            "worker_id": sa.String(255),
            "attempt_count": sa.Integer(),
            "cost_usd": sa.Numeric(12, 6),
            "cleanup_status": sa.String(24),
            "cleanup_error": sa.Text(),
            "human_review_status": sa.String(16),
            "human_reviewed_by": sa.String(255),
            "human_reviewed_at": sa.DateTime(timezone=True),
            "created_by": sa.String(255),
            "created_at": sa.DateTime(timezone=True),
            "started_at": sa.DateTime(timezone=True),
            "completed_at": sa.DateTime(timezone=True),
            "updated_at": sa.DateTime(timezone=True),
        }
        existing = _columns(bind, TABLE)
        for name, column in expected.items():
            if name not in existing:
                op.add_column(TABLE, sa.Column(name, column, nullable=True))
    for table, name, column in (
        (TABLE, "ix_video_analysis_jobs_tenant_id", ["tenant_id"]),
        (TABLE, "ix_video_analysis_jobs_status", ["status"]),
        (TABLE, "ix_video_analysis_jobs_cleanup_status", ["cleanup_status"]),
        (TABLE, "ix_video_analysis_jobs_created_at", ["created_at"]),
    ):
        if name not in _indexes(bind, table):
            op.create_index(name, table, column, unique=False)
    for table in ("social_posts", "reels_queue"):
        if table in _tables(bind) and "analysis_job_id" not in _columns(bind, table):
            op.add_column(table, sa.Column("analysis_job_id", sa.String(length=36), nullable=True))
            op.create_index(f"ix_{table}_analysis_job_id", table, ["analysis_job_id"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("social_posts", "reels_queue"):
        if table in _tables(bind) and "analysis_job_id" in _columns(bind, table):
            index = f"ix_{table}_analysis_job_id"
            if index in _indexes(bind, table):
                op.drop_index(index, table_name=table)
            op.drop_column(table, "analysis_job_id")
    if TABLE in _tables(bind):
        for index in _indexes(bind, TABLE):
            if index.startswith("ix_video_analysis_jobs_"):
                op.drop_index(index, table_name=TABLE)
        op.drop_table(TABLE)
