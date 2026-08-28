"""Tests for scripts/check_secrets_rotation.py — secret rotation age policy.

The script is the operator-friendly version of the doc/RUNBOOK.md
secret-rotation table. Tests verify:
- Fresh secret (< 80% of window) reports "ok"
- Secret between 80% and 100% of window reports "WARN"
- Secret past window reports "OVERDUE"
- Missing rotation date in manifest reports "BAD_DATE"
- --fail-on-overdue exit code is 1 when any secret is OVERDUE
- --fail-on-overdue exit code is 0 when all secrets are ok / warn
"""
import datetime as _dt
import json
import os
import subprocess
import sys

import pytest

SCRIPT = os.path.join(
    os.path.dirname(__file__),
    "..", "scripts", "check_secrets_rotation.py",
)
SCRIPT = os.path.abspath(SCRIPT)
PYTHON = sys.executable


def _run(tmp_path, rotated: dict, today: str, fail: bool = False):
    """Invoke the script with --rotated <tmp> --today <iso>."""
    p = tmp_path / "rotated.json"
    p.write_text(json.dumps(rotated))
    args = [PYTHON, SCRIPT, "--rotated", str(p), "--today", today]
    if fail:
        args.append("--fail-on-overdue")
    return subprocess.run(
        args, capture_output=True, text=True, cwd=os.path.dirname(SCRIPT)
    )


def test_status_fresh_secret_is_ok():
    today = _dt.date(2026, 8, 28)
    rotated = {"OPENAI_API_KEY": "2026-08-01"}  # 27 days, window 90
    from scripts.check_secrets_rotation import check_secrets
    rows = check_secrets(rotated, today)
    assert rows[0]["status"] == "ok"
    assert rows[0]["age_days"] == 27


def test_status_approaching_window_is_warn():
    today = _dt.date(2026, 8, 28)
    # 80 days, window 90 → 88% → WARN
    rotated = {"OPENAI_API_KEY": "2026-06-09"}
    from scripts.check_secrets_rotation import check_secrets
    rows = check_secrets(rotated, today)
    assert rows[0]["status"] == "WARN"


def test_status_past_window_is_overdue():
    today = _dt.date(2026, 8, 28)
    rotated = {"OPENAI_API_KEY": "2026-05-01"}  # 119 days, window 90
    from scripts.check_secrets_rotation import check_secrets
    rows = check_secrets(rotated, today)
    assert rows[0]["status"] == "OVERDUE"


def test_status_bad_date_reports_bad_date():
    from scripts.check_secrets_rotation import check_secrets
    rows = check_secrets({"OPENAI_API_KEY": "not-a-date"})
    assert rows[0]["status"] == "BAD_DATE"
    assert rows[0]["age_days"] == -1


def test_status_uses_default_window_for_unknown_secret():
    """A secret not in the policy table uses the 90-day default."""
    today = _dt.date(2026, 8, 28)
    from scripts.check_secrets_rotation import check_secrets
    rows = check_secrets({"MY_NEW_SECRET": "2026-08-01"}, today)
    assert rows[0]["window"] == 90
    assert rows[0]["status"] == "ok"


def test_render_markdown_includes_all_rows():
    today = _dt.date(2026, 8, 28)
    from scripts.check_secrets_rotation import check_secrets, render_markdown
    rotated = {
        "OPENAI_API_KEY":    "2026-05-01",  # OVERDUE
        "META_PAGE_TOKEN":   "2026-07-01",  # WARN (58d / 60d window)
        "TIKTOK_ACCESS_TOKEN":"not-a-date",  # BAD_DATE
    }
    md = render_markdown(check_secrets(rotated, today))
    assert "| secret | rotated_at |" in md
    assert "OVERDUE" in md
    assert "WARN" in md
    assert "BAD_DATE" in md
    # META is the only WARN row.
    assert md.count("| WARN |") == 1
    assert md.count("| OVERDUE |") == 1
    assert md.count("| BAD_DATE |") == 1


def test_cli_fails_on_overdue(tmp_path):
    rotated = {"OPENAI_API_KEY": "2020-01-01"}  # definitely overdue
    r = _run(tmp_path, rotated, "2026-08-28", fail=True)
    assert r.returncode == 1, f"expected 1, got {r.returncode} stdout={r.stdout}"


def test_cli_succeeds_when_only_warn(tmp_path):
    # 80 days old (window 90 → 88% → WARN, not OVERDUE)
    rotated = {"OPENAI_API_KEY": "2026-06-09"}
    r = _run(tmp_path, rotated, "2026-08-28", fail=True)
    assert r.returncode == 0, f"expected 0, got {r.returncode} stdout={r.stdout}"


def test_cli_errors_on_missing_manifest(tmp_path):
    r = subprocess.run(
        [PYTHON, SCRIPT, "--rotated", str(tmp_path / "nope.json"), "--today", "2026-08-28"],
        capture_output=True, text=True,
    )
    assert r.returncode == 2
    assert "not found" in r.stderr
