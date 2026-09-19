"""Add expiry metadata so abandoned publish attempts can be replayed safely."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0016_publish_attempt_leases"
down_revision = "0015_publish_state_constraints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("publish_attempts")}
    if "lease_expires_at" not in columns:
        op.add_column(
            "publish_attempts",
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("publish_attempts")}
    if "ix_publish_attempts_lease_expires_at" not in indexes:
        op.create_index(
            "ix_publish_attempts_lease_expires_at",
            "publish_attempts",
            ["lease_expires_at"],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("publish_attempts")}
    if "ix_publish_attempts_lease_expires_at" in indexes:
        op.drop_index("ix_publish_attempts_lease_expires_at", table_name="publish_attempts")
    columns = {item["name"] for item in sa.inspect(bind).get_columns("publish_attempts")}
    if "lease_expires_at" in columns:
        op.drop_column("publish_attempts", "lease_expires_at")
