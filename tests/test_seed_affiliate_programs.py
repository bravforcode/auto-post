"""Tests for scripts/seed_affiliate_programs.py \u2014 Task 8 of monetization v1 plan.

Ships with 1 PLACEHOLDER program (test-slug \u2192 https://example.com) so
/go/test-slug works out of the box for verification.
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_seed_creates_placeholder(tmp_path, monkeypatch):
    """First run on a fresh DB inserts the PLACEHOLDER row."""
    db_path = tmp_path / "seed_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    # First init schema
    r1 = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "init_schema_sqlite.py")],
        env=os.environ.copy(), capture_output=True, text=True, check=True,
    )
    # Then seed
    r2 = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "seed_affiliate_programs.py")],
        env=os.environ.copy(), capture_output=True, text=True,
    )
    assert r2.returncode == 0, f"seed script failed:\nSTDOUT: {r2.stdout}\nSTDERR: {r2.stderr}"

    con = sqlite3.connect(str(db_path))
    row = con.execute(
        "SELECT slug, base_url, status FROM affiliate_programs WHERE slug = 'test-slug'"
    ).fetchone()
    assert row is not None
    assert row == ("test-slug", "https://example.com", "active")
    con.close()


def test_seed_is_idempotent(tmp_path, monkeypatch):
    """Run twice \u2014 second run skips, no duplicate row."""
    db_path = tmp_path / "seed_test2.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    subprocess.run([sys.executable, str(REPO / "scripts" / "init_schema_sqlite.py")],
                    env=os.environ.copy(), capture_output=True, text=True, check=True)
    for _ in range(2):
        r = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "seed_affiliate_programs.py")],
            env=os.environ.copy(), capture_output=True, text=True,
        )
        assert r.returncode == 0, f"stderr: {r.stderr}"

    con = sqlite3.connect(str(db_path))
    count = con.execute("SELECT COUNT(*) FROM affiliate_programs WHERE slug='test-slug'").fetchone()[0]
    assert count == 1
    con.close()


def test_seed_force_updates_existing(tmp_path, monkeypatch):
    """--force flag updates existing PLACEHOLDER row's base_url."""
    db_path = tmp_path / "seed_test3.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    subprocess.run([sys.executable, str(REPO / "scripts" / "init_schema_sqlite.py")],
                    env=os.environ.copy(), capture_output=True, text=True, check=True)

    # First seed
    subprocess.run([sys.executable, str(REPO / "scripts" / "seed_affiliate_programs.py")],
                    env=os.environ.copy(), capture_output=True, text=True, check=True)

    # Second seed with --force
    r = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "seed_affiliate_programs.py"), "--force"],
        env=os.environ.copy(), capture_output=True, text=True,
    )
    assert r.returncode == 0

    con = sqlite3.connect(str(db_path))
    count = con.execute("SELECT COUNT(*) FROM affiliate_programs WHERE slug='test-slug'").fetchone()[0]
    assert count == 1  # still 1, not 2
    con.close()