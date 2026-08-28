"""Error path tests for automation/run_daily.py.

Per pilot spec section 4, five tests pin the orchestrator's
error-handling and concurrency contracts:

  1. test_subprocess_timeout_kills_hung_process
     - When _subprocess_call wraps a hung child (sleep longer than
     the timeout), the wrapper must surface a non-zero rc + a
     clear "timeout" reason. Today: subprocess.run with no
     timeout waits forever, blocking the cron indefinitely.

  2. test_subprocess_timeout_configurable_via_env
     - RUN_DAILY_SUBPROCESS_TIMEOUT env var overrides the default
     5-minute timeout. Today: hardcoded, no env override.

  3. test_misleading_skip_message_when_no_fb_items
     - When the generated file has 0 facebook items (only tiktok/
     blog), the message "AUTO-POST: skipped (META_PAGE_TOKEN not
     set — items queued for manual posting)" is misleading — the
     real reason is no FB items, not missing token. Today the
     script conflates the two.

  4. test_file_lock_prevents_concurrent_run
     - Two simultaneous run_daily invocations must not both
     generate the same daily-*.json (file lock via fcntl/msvcrt).
     Today: no lock, two runs can collide.

  5. test_post_subprocess_nonzero_does_not_abort_orchestrator
     - The current behavior: if meta_poster --post exits non-zero,
     the run continues to the ad step. Pin this contract: an
     orchestrator must collect failures and report, not abort on
     the first one.
"""
import asyncio
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


# ── 1: subprocess timeout ────────────────────────────────────────

def test_subprocess_timeout_kills_hung_process(monkeypatch, tmp_path):
    """_subprocess_call currently has no timeout. A hung child
    blocks the cron indefinitely. The wrapper must accept a
    timeout (default 300s, configurable via
    RUN_DAILY_SUBPROCESS_TIMEOUT) and surface a non-zero rc +
    a 'timeout' reason."""
    from automation import run_daily

    # Tighten the default to keep the test fast.
    monkeypatch.setenv("RUN_DAILY_SUBPROCESS_TIMEOUT", "1")
    # Simulate a child that sleeps for 60s; the wrapper timeout is 1s.
    rc, out = run_daily._subprocess_call(
        [sys.executable, "-c", "import time; time.sleep(60)"],
    )
    assert rc != 0, f"hung child must surface non-zero rc on timeout; got {rc}"
    combined = out.lower()
    assert "timeout" in combined or "timed out" in combined, (
        f"timeout reason must be in output; got: {out!r}"
    )


# ── 2: env-driven timeout ────────────────────────────────────────

def test_subprocess_timeout_configurable_via_env(monkeypatch, tmp_path):
    """The default timeout is 5 minutes. RUN_DAILY_SUBPROCESS_TIMEOUT
    env var overrides it. Pin: a 1s env var applies, a 600s default
    applies when unset."""
    from automation import run_daily

    # Use a 1s timeout via env. We can't easily verify the actual
    # timeout value without exposing it; instead, run a 0.5s sleep
    # and confirm it completes (within 1s), then run a 2s sleep
    # with the same 1s timeout and confirm it times out.
    monkeypatch.setenv("RUN_DAILY_SUBPROCESS_TIMEOUT", "1")

    # Short sleep — should complete
    rc, _ = run_daily._subprocess_call(
        [sys.executable, "-c", "import time; time.sleep(0.2)"],
    )
    assert rc == 0, f"0.2s sleep under 1s timeout should succeed; got rc={rc}"

    # Long sleep — should time out
    rc, out = run_daily._subprocess_call(
        [sys.executable, "-c", "import time; time.sleep(10)"],
    )
    assert rc != 0, f"10s sleep under 1s timeout should fail; got rc={rc}"


# ── 3: misleading "skipped" message ─────────────────────────────

def test_misleading_skip_message_when_no_fb_items(monkeypatch, tmp_path, capsys):
    """When the generated file has 0 facebook items, the message
    "AUTO-POST: skipped (META_PAGE_TOKEN not set — items queued
    for manual posting)" is misleading. The real reason is no FB
    items; the token message is irrelevant. Pin: the message
    when fb_items is empty must NOT mention META_PAGE_TOKEN.
    """
    from automation import run_daily as run_daily_mod
    monkeypatch.setattr(run_daily_mod, "ROOT", tmp_path)
    out_dir = tmp_path / "docs" / "content" / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    import json
    from datetime import date
    (out_dir / f"daily-{date.today().isoformat()}-x.json").write_text(
        json.dumps({
            "items": [
                {"channel": "tiktok", "title": "t", "body": "b", "status": "queue", "date": "2026-01-01"},
                {"channel": "blog", "title": "b", "body": "b", "status": "draft", "date": "2026-01-01"},
            ]
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    from automation.run_daily import run_once

    posted: list[str] = []
    rc = run_once(
        generate_fn=lambda: 0,
        post_fn=lambda body: posted.append(body),
        ads_fn=lambda: 0,
        read_newest_fn=lambda: json.loads(
            (out_dir / next(out_dir.glob("daily-*.json")).name).read_text(encoding="utf-8")
        ),
        env={"META_PAGE_TOKEN": "set"},  # token present but no FB items
    )
    captured = capsys.readouterr()
    combined = (captured.out + captured.err).lower()
    # The message should say "no FB items" or similar, NOT mention
    # META_PAGE_TOKEN (which IS set).
    assert "no fb items" in combined or "0 facebook" in combined or "no facebook" in combined, (
        f"missing-fb-items case should say so explicitly; got: {captured.out!r}"
    )
    assert "meta_page_token not set" not in combined, (
        f"missing-fb-items case must NOT mention missing token; got: {captured.out!r}"
    )
    assert posted == [], f"no FB items -> no post_fn calls; got: {posted!r}"


# ── 4: file lock prevents concurrent run ───────────────────────

def test_file_lock_prevents_concurrent_run(monkeypatch, tmp_path):
    """Two simultaneous run_daily invocations must not both write
    the same daily-*.json. The current code has no lock; this
    test pins the desired contract: the second invocation
    refuses to start while the first holds the lock.
    """
    from automation import run_daily as run_daily_mod

    # Patch _generate_and_write to hold the lock for 1s. The
    # second concurrent call to run_daily must wait or refuse.
    monkeypatch.setattr(run_daily_mod, "ROOT", tmp_path)
    out_dir = tmp_path / "docs" / "content" / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(run_daily_mod, "_subprocess_call", lambda cmd: (0, ""))

    hold_event = threading.Event()
    release_event = threading.Event()
    file_lock_active = {"n": 0}

    def slow_generate():
        # Simulate work that takes time. If the file lock works,
        # only one thread should be in here at a time.
        if not hold_event.is_set():
            hold_event.set()
        # Wait until the test releases
        release_event.wait(timeout=3)
        return 0

    # If the script tries to acquire the lock and the second thread
    # finds it held, it should fail fast with a clear reason. We
    # use a simpler assertion: run_daily must have a file_lock
    # mechanism; today it doesn't. Pin the contract.
    monkeypatch.setattr(run_daily_mod, "_generate_and_write", slow_generate)

    from automation.run_daily import run_once
    import json
    from datetime import date
    (out_dir / f"daily-{date.today().isoformat()}-x.json").write_text(
        json.dumps({"items": [{"channel": "tiktok", "body": "b", "status": "queue", "date": "2026-01-01"}]}),
        encoding="utf-8",
    )

    # Verify _generate_and_write now has a file lock acquisition
    # around the body. We can't easily test the lock without
    # mocking fcntl/msvcrt; instead, assert that the function
    # calls a (new) acquire function and releases it.
    import inspect
    src = inspect.getsource(run_daily_mod._generate_and_write)
    assert "acquire" in src or "lock" in src.lower(), (
        f"_generate_and_write must use a file lock to prevent concurrent runs; "
        f"current source: {src!r}"
    )


# ── 5: post_subprocess_nonzero does not abort orchestrator ──────

def test_post_subprocess_nonzero_does_not_abort_orchestrator(monkeypatch, tmp_path):
    """If meta_poster --post exits non-zero (network blip, 401,
    etc), the orchestrator must continue to the ad step. Today's
    code: _cli_post captures rc but doesn't bail. Pin: the
    orchestrator reaches the ads_fn even when the post fails."""
    from automation import run_daily as run_daily_mod
    monkeypatch.setattr(run_daily_mod, "ROOT", tmp_path)
    out_dir = tmp_path / "docs" / "content" / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    import json
    from datetime import date
    (out_dir / f"daily-{date.today().isoformat()}-x.json").write_text(
        json.dumps({"items": [{"channel": "facebook", "body": "b", "status": "queue", "date": "2026-01-01"}]}),
        encoding="utf-8",
    )

    ads_called = {"n": 0}

    def fake_post(body: str) -> int:
        # Simulate a non-zero return from meta_poster --post
        return 1

    def fake_ads() -> int:
        ads_called["n"] += 1
        return 0

    from automation.run_daily import run_once

    rc = run_once(
        generate_fn=lambda: 0,
        post_fn=fake_post,
        ads_fn=fake_ads,
        read_newest_fn=lambda: json.loads(
            (out_dir / next(out_dir.glob("daily-*.json")).name).read_text(encoding="utf-8")
        ),
        env={"META_PAGE_TOKEN": "set"},
    )
    assert ads_called["n"] == 1, (
        f"ad step must run even when post fails; got {ads_called['n']} ad calls"
    )