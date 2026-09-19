"""Allow durable publishing/partial states in legacy status constraints."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0015_publish_state_constraints"
down_revision = "0014_publish_attempts"
branch_labels = None
depends_on = None


_STATUS_CONSTRAINTS = {
    "social_posts": (
        "ck_social_status",
        "status IN ('pending','draft','review','approved','publishing','published','failed','manual_required','archived')",
        "status IN ('pending','draft','review','approved','published','failed','archived')",
    ),
    "reels_queue": (
        "ck_reel_status",
        "status IN ('pending','uploading','ready','published','partial','failed')",
        "status IN ('pending','uploading','ready','published','failed')",
    ),
}


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _replace_constraint(table: str, name: str, expression: str, *, sqlite: bool) -> None:
    if sqlite:
        # SQLite cannot ALTER TABLE DROP CONSTRAINT. Alembic's batch mode
        # recreates only this table and preserves its data/indexes.
        with op.batch_alter_table(table, recreate="always") as batch:
            batch.drop_constraint(name, type_="check")
            batch.create_check_constraint(name, expression)
        return
    inspector = sa.inspect(op.get_bind())
    names = {item.get("name") for item in inspector.get_check_constraints(table)}
    if name in names:
        op.drop_constraint(name, table_name=table, type_="check")
    op.create_check_constraint(name, table, expression)


def upgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)
    for table, (name, expression, _) in _STATUS_CONSTRAINTS.items():
        if table in tables:
            _replace_constraint(
                table,
                name,
                expression,
                sqlite=bind.dialect.name == "sqlite",
            )


def downgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)
    for table, (name, _, expression) in _STATUS_CONSTRAINTS.items():
        if table in tables:
            _replace_constraint(
                table,
                name,
                expression,
                sqlite=bind.dialect.name == "sqlite",
            )
