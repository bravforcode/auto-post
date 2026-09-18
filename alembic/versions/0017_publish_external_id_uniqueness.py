"""Prevent one provider receipt from being attached to two attempts."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0017_publish_external_id_uniqueness"
down_revision = "0016_publish_attempt_leases"
branch_labels = None
depends_on = None


INDEX = "ux_publish_attempts_provider_external_id"
VERSION_TABLE = "alembic_version"
VERSION_COLUMN = "version_num"
VERSION_LENGTH = 255


def _ensure_version_table_capacity() -> None:
    """Allow Alembic to stamp revision identifiers longer than 32 chars.

    Alembic's default version table uses ``VARCHAR(32)``, while this revision
    (and the next one) has a longer identifier.  Widen the existing table
    before Alembic writes this revision number.  SQLite needs batch DDL for
    the same change; PostgreSQL can alter the column in place.
    """
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if VERSION_TABLE not in set(inspector.get_table_names()):
        return

    column = next(
        (item for item in inspector.get_columns(VERSION_TABLE) if item["name"] == VERSION_COLUMN),
        None,
    )
    if column is None:
        return
    current_length = getattr(column["type"], "length", None)
    if current_length is None or current_length >= VERSION_LENGTH:
        return

    target_type = sa.String(length=VERSION_LENGTH)
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(VERSION_TABLE) as batch_op:
            batch_op.alter_column(
                VERSION_COLUMN,
                existing_type=column["type"],
                type_=target_type,
                existing_nullable=bool(column["nullable"]),
            )
        return

    op.alter_column(
        VERSION_TABLE,
        VERSION_COLUMN,
        existing_type=column["type"],
        type_=target_type,
        existing_nullable=bool(column["nullable"]),
    )


def upgrade() -> None:
    _ensure_version_table_capacity()
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "publish_attempts" not in tables:
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("publish_attempts")}
    if INDEX not in indexes:
        op.create_index(
            INDEX,
            "publish_attempts",
            ["provider", "external_id"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    if "publish_attempts" not in set(sa.inspect(bind).get_table_names()):
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("publish_attempts")}
    if INDEX in indexes:
        op.drop_index(INDEX, table_name="publish_attempts")
