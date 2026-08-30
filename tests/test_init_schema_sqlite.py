"""Tests for the SQLite-native init_schema script.

This script is the v1 substitute for the Postgres-only scripts/init_schema.py
(Docker daemon is dead on this machine, so we need a no-Docker path).
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_init_schema_sqlite_creates_tables(tmp_path, monkeypatch):
    """Run init on a fresh sqlite file, expect all business tables created."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    r = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "init_schema_sqlite.py")],
        env=os.environ.copy(), capture_output=True, text=True, timeout=30,
    )
    assert r.returncode == 0, f"init_schema_sqlite.py failed:\nSTDOUT: {r.stdout}\nSTDERR: {r.stderr}"

    con = sqlite3.connect(str(db_path))
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    con.close()

    # Verify the new v1 tables exist
    assert "funnel_events" in tables, f"missing funnel_events in {tables}"
    assert "processed_stripe_events" in tables, f"missing processed_stripe_events in {tables}"
    # Verify some existing tables also created
    assert "revenue_snapshots" in tables
    assert "affiliate_programs" in tables
    assert "content_articles" in tables


def test_init_schema_sqlite_is_idempotent(tmp_path, monkeypatch):
    """Run twice \u2014 second run is no-op, no error."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    for _ in range(2):
        r = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "init_schema_sqlite.py")],
            env=os.environ.copy(), capture_output=True, text=True, timeout=30,
        )
        assert r.returncode == 0, f"stderr: {r.stderr}"


def test_init_schema_sqlite_drop_then_create(tmp_path, monkeypatch):
    """--drop then create should work cleanly."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    # First create
    r1 = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "init_schema_sqlite.py")],
        env=os.environ.copy(), capture_output=True, text=True, timeout=30,
    )
    assert r1.returncode == 0

    # Then drop + create
    r2 = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "init_schema_sqlite.py"), "--drop"],
        env=os.environ.copy(), capture_output=True, text=True, timeout=30,
    )
    assert r2.returncode == 0, f"stderr: {r2.stderr}"

    con = sqlite3.connect(str(db_path))
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    con.close()
    assert "funnel_events" in tables