from __future__ import annotations

import subprocess

import pytest


def test_verify_migrations_requires_explicit_postgres_url(monkeypatch):
    from scripts import verify_migrations

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL is required"):
        verify_migrations._database_url()

    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///tmp/test.db")
    with pytest.raises(SystemExit, match="PostgreSQL"):
        verify_migrations._database_url()


def test_verify_migrations_does_not_echo_failed_alembic_output(monkeypatch, capsys):
    from scripts import verify_migrations

    class Result:
        returncode = 1
        stdout = "dsn=postgresql://user:password@db/private"
        stderr = "provider token=secret"

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: Result())
    with pytest.raises(SystemExit, match="MIGRATION_FAILED"):
        verify_migrations._run_upgrade({"DATABASE_URL": "postgresql+asyncpg://redacted"})
    assert "password" not in capsys.readouterr().out
    assert "secret" not in capsys.readouterr().err
