"""Prompt versions: per-task versioned prompt templates.

Additive-only; safe on fresh installs and existing DBs. Seeded by
scripts/seed_prompt_versions.py with v1 templates extracted from the
hardcoded constants in backend/content_engine_service.py.

Revision ID: 0006_prompt_versions
Revises: 0005_embedding_cache
Create Date: 2026-08-26
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_prompt_versions"
down_revision: Union[str, None] = "0005_embedding_cache"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "prompt_versions" in insp.get_table_names():
        return  # model-driven create_all already made it
    op.create_table(
        "prompt_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_name", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("task_name", "version", name="uq_prompt_task_version"),
    )
    op.create_index(
        op.f("ix_prompt_versions_task_name"),
        "prompt_versions",
        ["task_name"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "prompt_versions" not in insp.get_table_names():
        return
    # Use IF EXISTS so downgrade is idempotent when the table was
    # created via Base.metadata.create_all (which may have created the
    # table without this index, causing the earlier early-return path
    # to skip op.create_index). Without IF EXISTS the downgrade would
    # fail with UndefinedObjectError and block `alembic downgrade base`.
    op.execute("DROP INDEX IF EXISTS ix_prompt_versions_task_name")
    op.execute("DROP TABLE IF EXISTS prompt_versions")
