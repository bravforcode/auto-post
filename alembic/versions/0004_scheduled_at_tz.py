"""scheduled_at -> TIMESTAMPTZ on content_articles (aligns upgraded DBs with model).

Model declares DateTime(timezone=True); legacy 0002 created naive TIMESTAMP on
pre-existing DBs. Aware datetimes into a naive PG column is asyncpg-fragile.

Revision ID: 0004_scheduled_at_tz
Revises: 0003_youtube_reels
Create Date: 2026-08-26
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_scheduled_at_tz"
down_revision: Union[str, None] = "0003_youtube_reels"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return  # sqlite has no TZ-aware type; model default is fine there
    insp = sa.inspect(op.get_bind())
    cols = {c["name"]: c for c in insp.get_columns("content_articles")}
    col = cols.get("scheduled_at")
    if col is None:
        return
    if str(col["type"]).upper().startswith("TIMESTAMP") and "TIMEZONE" not in str(col["type"]).upper():
        op.execute("ALTER TABLE content_articles ALTER COLUMN scheduled_at TYPE TIMESTAMPTZ")


def downgrade() -> None:
    if not _is_postgres():
        return
    insp = sa.inspect(op.get_bind())
    cols = {c["name"]: c for c in insp.get_columns("content_articles")}
    col = cols.get("scheduled_at")
    if col is not None and "TIMEZONE" in str(col["type"]).upper():
        op.execute("ALTER TABLE content_articles ALTER COLUMN scheduled_at TYPE TIMESTAMP")
