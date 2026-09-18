"""Add immutable analysis attempts and recovery leases."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0013_video_analysis_runs"
down_revision = "0012_video_analysis_idempotency"
branch_labels = None
depends_on = None

JOBS = "video_analysis_jobs"
RUNS = "video_analysis_runs"


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _columns(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_columns(table)} if table in _tables(bind) else set()


def _indexes(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_indexes(table)} if table in _tables(bind) else set()


def upgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)
    if RUNS not in tables and JOBS in tables:
        op.create_table(
            RUNS,
            sa.Column("run_id", sa.String(length=36), primary_key=True),
            sa.Column("job_id", sa.String(length=36), nullable=False),
            sa.Column("attempt", sa.Integer(), nullable=False),
            sa.Column("lease_token", sa.String(length=96), nullable=False),
            sa.Column("claimed_by", sa.String(length=255), nullable=False),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("stage", sa.String(length=32), nullable=False, server_default="claim"),
            sa.Column("stage_status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("input_sha256", sa.String(length=64), nullable=False),
            sa.Column("result_sha256", sa.String(length=64), nullable=True),
            sa.Column("usage", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("telemetry", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["job_id"], [f"{JOBS}.id"], ondelete="CASCADE"),
            sa.CheckConstraint(
                "stage_status IN ('pending','running','completed','failed','expired','cancelled')",
                name="ck_video_analysis_run_stage_status",
            ),
        )
    if RUNS in _tables(bind):
        for name, columns, unique in (
            ("ix_video_analysis_runs_job_id", ["job_id"], False),
            ("ix_video_analysis_runs_lease_expires_at", ["lease_expires_at"], False),
            ("ux_video_analysis_runs_job_attempt", ["job_id", "attempt"], True),
        ):
            if name not in _indexes(bind, RUNS):
                op.create_index(name, RUNS, columns, unique=unique)
    if JOBS in _tables(bind):
        expected = {
            "active_run_id": sa.String(36),
            "lease_token": sa.String(96),
            "lease_expires_at": sa.DateTime(timezone=True),
            "input_sha256": sa.String(64),
            "analysis_result_hash": sa.String(64),
        }
        existing = _columns(bind, JOBS)
        for name, column in expected.items():
            if name not in existing:
                op.add_column(JOBS, sa.Column(name, column, nullable=True))
        for name, column in (
            ("ix_video_analysis_jobs_active_run_id", ["active_run_id"]),
            ("ix_video_analysis_jobs_lease_expires_at", ["lease_expires_at"]),
        ):
            if name not in _indexes(bind, JOBS):
                op.create_index(name, JOBS, column, unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    if JOBS in _tables(bind):
        for name in ("ix_video_analysis_jobs_active_run_id", "ix_video_analysis_jobs_lease_expires_at"):
            if name in _indexes(bind, JOBS):
                op.drop_index(name, table_name=JOBS)
        for column in ("analysis_result_hash", "input_sha256", "lease_expires_at", "lease_token", "active_run_id"):
            if column in _columns(bind, JOBS):
                op.drop_column(JOBS, column)
    if RUNS in _tables(bind):
        for name in ("ux_video_analysis_runs_job_attempt", "ix_video_analysis_runs_lease_expires_at", "ix_video_analysis_runs_job_id"):
            if name in _indexes(bind, RUNS):
                op.drop_index(name, table_name=RUNS)
        op.drop_table(RUNS)
