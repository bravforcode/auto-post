"""Embedding cache: dedupe OpenAI embedding calls by text hash.

Additive-only; safe on fresh installs and existing DBs. The pgvector extension
is ensured here because the embedding column uses the vector type on Postgres
(sqlite dev falls back to JSON, matching the model variant).

Revision ID: 0005_embedding_cache
Revises: 0004_scheduled_at_tz
Create Date: 2026-08-26
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0005_embedding_cache"
down_revision: Union[str, None] = "0004_scheduled_at_tz"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "embedding_cache" in insp.get_table_names():
        return  # model-driven create_all already made it
    if _is_postgres():
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        embedding_type = Vector(1536)
    else:
        embedding_type = sa.JSON()  # sqlite dev fallback (matches VECTOR_1536_SAFE)
    op.create_table(
        "embedding_cache",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("model", sa.String(64), nullable=True),
        sa.Column("dims", sa.Integer(), nullable=True),
        sa.Column("embedding", embedding_type, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        op.f("ix_embedding_cache_text_hash"),
        "embedding_cache",
        ["text_hash"],
        unique=True,
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "embedding_cache" not in insp.get_table_names():
        return
    op.execute("DROP INDEX IF EXISTS ix_embedding_cache_text_hash")
    op.execute("DROP TABLE IF EXISTS embedding_cache")
