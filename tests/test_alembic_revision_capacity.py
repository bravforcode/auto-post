"""Regression tests for Alembic revision identifiers longer than 32 bytes."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text


def test_long_revision_stamp_has_capacity_before_migration_updates_version(monkeypatch):
    """The 0017 migration must widen Alembic's default 32-char version column."""
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0017_publish_external_id_uniqueness.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0017", migration_path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")

    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE alembic_version ("
                "version_num VARCHAR(32) NOT NULL PRIMARY KEY"
                ")"
            )
        )
        connection.execute(
            text(
                "INSERT INTO alembic_version(version_num) "
                "VALUES ('0016_publish_attempt_leases')"
            )
        )
        operations = Operations(MigrationContext.configure(connection))
        monkeypatch.setattr(migration, "op", operations)

        migration.upgrade()

        version_column = inspect(connection).get_columns("alembic_version")[0]

    assert version_column["type"].length >= 255
