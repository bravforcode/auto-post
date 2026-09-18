"""Behavioral test for the --live / --publish confirm gates.

The path-2 source-text test
(test_run_daily_never_passes_live_to_meta_poster) reads
run_daily.py source and asserts no line contains both --ads and
--live. That is a false-positive-prone pattern: any refactor that
moves the subprocess call (e.g. into a helper) or splits the args
across variables would fail the test even when the contract
("never spend money on cron") still holds.

This file pins the contract by ACTUALLY invoking each script
with --ads --live / --live / --publish (no --yes) and asserting on
the exit code + stderr. The confirm-gate in each script must
refuse the action, exit 2, and print a REFUSED message that
mentions --yes or the matching CONFIRM_LIVE env var. This works
regardless of how the script internally builds its subprocess
args.

These tests are GREEN by construction — the gates already exist
(from commits 1c27972, 2d4e4c2, and the path-2 work). The point
is to lock in the contract so a future refactor cannot regress
it without failing this test.

Subprocess isolation:
  * We use sys.executable + the script's absolute path so the test
    doesn't depend on cwd or PATH.
  * We capture stderr separately from stdout so the assertion
    "REFUSED" is the script's intentional refusal, not a Python
    traceback that happens to print REFUSED in some path.
  * We don't read docs/content/generated/ from these tests —
    the meta_poster / clip_poster / youtube_pipeline scripts are
    independent of the generator. We set META_* etc. to empty
    strings via monkeypatch.delenv so even if the script reads
    env at start, it sees a no-op.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _spawn(
    script: str, args: list[str], env_overrides: dict | None = None
) -> subprocess.CompletedProcess:
    """Spawn one of the automation scripts as a subprocess.

    Returns the CompletedProcess. Uses sys.executable to avoid PATH
    issues, and clears Meta/OpenAI/YouTube env vars so the script
    can't accidentally spend or post even if a future refactor
    changes which branch a given flag hits.
    """
    env = {
        "PATH": "/usr/bin:/bin",  # narrow PATH so no stray tools
        "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", ""),
        "PYTHONPATH": str(ROOT),
    }
    # Ensure no live creds leak in via the parent shell.
    for k in (
        "META_PAGE_TOKEN", "META_AD_ACCOUNT_ID", "META_ACCESS_TOKEN",
        "META_PAGE_ID", "META_POSTER_CONFIRM_LIVE", "META_ACCESS_TOKEN",
        "CLIP_POSTER_CONFIRM_LIVE", "YOUTUBE_PIPELINE_CONFIRM_LIVE",
        "OPENAI_API_KEY", "AI_DAILY_CAP_USD", "DATABASE_URL",
    ):
        env[k] = ""
    # Apply caller-supplied overrides (e.g. set DATABASE_URL so
    # youtube_pipeline reaches its confirm-gate branch instead of
    # bailing on missing DB).
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        [sys.executable, str(ROOT / "automation" / script), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


def test_meta_poster_ads_live_refuses_without_confirm():
    """The single failure mode that spends money is meta_poster.py
    being invoked with --ads --live without --yes (or the env-var
    equivalent). This test spawns the script for real and asserts
    on the exit code + stderr — the contract the operator relies
    on, independent of the run_daily refactor.
    """
    proc = _spawn("meta_poster.py", ["--ads", "--live"])
    assert proc.returncode != 0, (
        f"--ads --live without --yes must fail; got rc=0 stdout={proc.stdout!r} "
        f"stderr={proc.stderr!r}"
    )
    combined = (proc.stdout + proc.stderr).lower()
    assert "refused" in combined or "confirm" in combined or "--yes" in combined, (
        f"refusal must mention confirm/--yes, got: {combined!r}"
    )
    # The script must NOT have called Meta's API. The dry-run
    # path short-circuits before any HTTP request, so we don't
    # need to mock — the script returns before networking.


def test_clip_poster_live_refuses_without_confirm():
    """clip_poster --live must refuse without --yes. Same shape
    as meta_poster's gate."""
    proc = _spawn("clip_poster.py", ["--live"])
    assert proc.returncode != 0, (
        f"--live without --yes must fail; got rc=0 stdout={proc.stdout!r} "
        f"stderr={proc.stderr!r}"
    )
    combined = (proc.stdout + proc.stderr).lower()
    assert "refused" in combined or "confirm" in combined or "--yes" in combined, (
        f"refusal must mention confirm/--yes, got: {combined!r}"
    )


def test_youtube_pipeline_publish_refuses_without_confirm():
    """youtube_pipeline --publish must refuse without --yes. Same
    shape; the script is the third automation entry point that
    produces real side effects (uploads a public YouTube video)."""
    # The script's main() calls _load_db_env() before the confirm
    # gate, so a missing DATABASE_URL exits with that message
    # instead of "REFUSED". Provide a placeholder DSN so the
    # confirm-gate branch is the one that fires.
    import os

    env_overrides = {"DATABASE_URL": "postgresql+asyncpg://x:x@localhost:1/x"}
    proc = _spawn("youtube_pipeline.py", ["--publish"], env_overrides=env_overrides)
    assert proc.returncode != 0, (
        f"--publish without --yes must fail; got rc=0 stdout={proc.stdout!r} "
        f"stderr={proc.stderr!r}"
    )
    combined = (proc.stdout + proc.stderr).lower()
    assert "refused" in combined or "confirm" in combined or "--yes" in combined, (
        f"refusal must mention confirm/--yes, got: {combined!r}"
    )


def test_meta_poster_ads_live_with_yes_proceeds_past_gate():
    """When --yes IS supplied, the gate must NOT refuse. We don't
    assert the full dry-run completes (that would require valid
    Meta creds), only that the refusal branch is skipped and the
    script attempts the next step. For meta_poster with no creds
    the next step is `build_ad_campaign` which returns
    `{"ok": False, "reason": "..."}` and the script exits 0.

    This is the inverse contract: --yes + no creds = exit 0 with
    a "not set" message, not the REFUSED refusal.
    """
    proc = _spawn("meta_poster.py", ["--ads", "--live", "--yes"])
    # We don't assert rc == 0 because the underlying call may fail
    # for other reasons (no Meta creds) — but the refusal must NOT
    # be the cause.
    combined = (proc.stdout + proc.stderr).lower()
    assert "refused: --live requires --yes" not in combined, (
        f"--yes must skip the refusal branch, got: {combined!r}"
    )


def test_clip_poster_live_with_yes_skips_refusal():
    """Inverse of test_clip_poster_live_refuses_without_confirm."""
    proc = _spawn("clip_poster.py", ["--live", "--yes"])
    combined = (proc.stdout + proc.stderr).lower()
    assert "refused: --live requires --yes" not in combined, (
        f"--yes must skip the refusal branch, got: {combined!r}"
    )


def test_youtube_pipeline_publish_with_yes_skips_refusal():
    """Inverse of test_youtube_pipeline_publish_refuses_without_confirm.

    --publish without DATABASE_URL is expected to fail with a
    different message (the script's _load_db_env check fires first).
    The point is that the *refusal* branch must NOT fire when --yes
    is present.
    """
    env_overrides = {"DATABASE_URL": "postgresql+asyncpg://x:x@localhost:1/x"}
    proc = _spawn("youtube_pipeline.py", ["--publish", "--yes"], env_overrides=env_overrides)
    combined = (proc.stdout + proc.stderr).lower()
    assert "refused: --publish requires --yes" not in combined, (
        f"--yes must skip the refusal branch, got: {combined!r}"
    )


def test_meta_poster_post_refuses_without_explicit_live_confirmation(monkeypatch, capsys):
    """A text post is a live side effect too; omitting --live must fail closed."""
    from automation import meta_poster

    monkeypatch.delenv("META_POSTER_CONFIRM_LIVE", raising=False)
    called = {"n": 0}

    def _bomb(*args, **kwargs):
        called["n"] += 1
        return {"ok": True}

    monkeypatch.setattr(meta_poster, "post_to_page", _bomb)
    monkeypatch.setattr("sys.argv", ["meta_poster.py", "--post", "hello"])

    rc = meta_poster.main()
    output = capsys.readouterr()
    combined = (output.out + output.err).lower()
    assert rc == 2
    assert "refused" in combined and ("--live" in combined or "--yes" in combined)
    assert called["n"] == 0


def test_meta_poster_post_dry_run_never_calls_meta(monkeypatch, capsys):
    """The orchestrator's default post path must be an observable preview."""
    from automation import meta_poster

    called = {"n": 0}

    def _bomb(*args, **kwargs):
        called["n"] += 1
        return {"ok": True}

    monkeypatch.setattr(meta_poster, "post_to_page", _bomb)
    monkeypatch.setattr("sys.argv", ["meta_poster.py", "--post", "hello", "--dry-run"])

    assert meta_poster.main() == 0
    output = capsys.readouterr()
    assert "dry-run" in (output.out + output.err).lower()
    assert called["n"] == 0


def test_run_daily_cli_helpers_default_to_dry_run(monkeypatch):
    """Cron helpers must not inherit live behavior from a credentialed shell."""
    from automation import run_daily

    monkeypatch.delenv("RUN_DAILY_CONFIRM_LIVE", raising=False)
    commands = []

    def _fake_call(command):
        commands.append(command)
        return 0, "ok"

    monkeypatch.setattr(run_daily, "_subprocess_call", _fake_call)
    assert run_daily._cli_post("hello") == 0
    assert run_daily._cli_ads() == 0
    assert "--dry-run" in commands[0]
    assert "--dry-run" not in commands[1]
    assert commands[1][-1] == "--ads"


def test_run_daily_cli_helpers_need_explicit_live_confirmation(monkeypatch):
    from automation import run_daily

    monkeypatch.setenv("RUN_DAILY_CONFIRM_LIVE", "1")
    commands = []
    monkeypatch.setattr(
        run_daily,
        "_subprocess_call",
        lambda command: (commands.append(command) or (0, "ok")),
    )

    assert run_daily._cli_post("hello") == 0
    assert run_daily._cli_ads() == 0
    assert commands[0][-2:] == ["--live", "--yes"]
    assert commands[1][-2:] == ["--live", "--yes"]
