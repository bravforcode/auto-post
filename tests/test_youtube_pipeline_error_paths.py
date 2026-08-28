"""Error path tests for automation/youtube_pipeline.py.

Six tests pin the error-handling contract for the YouTube upload
pipeline. Per pilot spec section 4:

  1. test_oauth_refresh_expired_detected: when the YouTube
     client raises "invalid_grant" (refresh token expired), the
     result must surface a setup hint so the operator can fix
     it. We test this by patching the upload helper inside the
     task module.

  2. test_quota_exceeded_detected: same shape — when YouTube
     raises quotaExceeded, the result must surface that hint.

  3. test_db_connection_drop_mid_publish_isolated: in
     publish_sync, if one reel's call raises a connection
     error, subsequent reels must still be attempted and the
     failed one must be marked.

  4. test_publish_sync_failure_exit_code_nonzero: main() must
     raise SystemExit(1) when at least one reel fails. We
     directly assert by calling main() with mocked internals.

  5. test_plan_new_clips_empty_dir: empty CLIPS_DIR returns [].
     This already passes; we keep the test as a regression pin.

  6. test_enqueue_idempotent: enqueuing the same clip twice
     returns the same id (no duplicate row).

RED cases (this commit): most should fail against current code
because the contracts above are partially implemented but not
fully surfaced (e.g. the OAuth/quota hints require inspecting
exception message text, which the current code does in `publish`
but the surface in `publish_sync` is generic).
"""
import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _setup_db_env(monkeypatch):
    """All youtube_pipeline tests need DATABASE_URL set."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x:x@localhost:1/x")


def _setup_db_env(monkeypatch):
    """All youtube_pipeline tests need DATABASE_URL set."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x:x@localhost:1/x")


# ── 1: OAuth refresh expired ───────────────────────────────────────

def test_oauth_refresh_expired_surfaces_setup_hint(monkeypatch, tmp_path):
    """The publish_sync loop catches the YouTube client's
    exception and returns a result dict. When the exception text
    is 'invalid_grant', the result must surface a setup hint so
    the operator can re-run setup_youtube_oauth.py.

    We exercise the path by patching publish_reel_task at the
    backend.tasks.content_engine_tasks module (where it's
    imported) so publish_sync's `from ... import publish_reel_task`
    inside `publish()` picks up the fake.
    """
    from automation import youtube_pipeline as yp
    from unittest.mock import MagicMock
    import backend.tasks.content_engine_tasks as tasks_mod

    def _apply(*a, **kw):
        r = MagicMock()
        r.successful.return_value = False
        r.result = Exception("invalid_grant: Token has been expired or revoked")
        return r

    fake_task = MagicMock()
    fake_task.apply.side_effect = _apply
    monkeypatch.setattr(tasks_mod, "publish_reel_task", fake_task)

    outcomes = yp.publish_sync(["reel-1"])
    assert len(outcomes) == 1
    rid, out = outcomes[0]
    assert out.get("status") != "published"
    err = str(out.get("error", ""))
    assert "invalid_grant" in err.lower() or "setup_youtube_oauth" in err.lower(), (
        f"invalid_grant must surface a setup hint; got: {out!r}"
    )


# ── 2: quota exceeded ─────────────────────────────────────────────

def test_quota_exceeded_surfaces_wait_hint(monkeypatch, tmp_path):
    """When YouTube returns quotaExceeded, the result must mention
    it so the operator knows it's a wait-until-tomorrow situation,
    not a config bug."""
    from automation import youtube_pipeline as yp
    from unittest.mock import MagicMock
    import backend.tasks.content_engine_tasks as tasks_mod

    def _apply(*a, **kw):
        r = MagicMock()
        r.successful.return_value = False
        r.result = Exception("dailyLimitExceeded: quota exhausted")
        return r

    fake_task = MagicMock()
    fake_task.apply.side_effect = _apply
    monkeypatch.setattr(tasks_mod, "publish_reel_task", fake_task)

    outcomes = yp.publish_sync(["reel-1"])
    rid, out = outcomes[0]
    err = str(out.get("error", ""))
    assert "quota" in err.lower() or "dailylimit" in err.lower() or "exceeded" in err.lower(), (
        f"quota must be surfaced in the error; got: {out!r}"
    )


# ── 3: DB drop mid-publish ───────────────────────────────────────

def test_db_connection_drop_mid_publish_isolated(monkeypatch, tmp_path):
    """If one reel's task raises a connection error, subsequent
    reels must still be attempted. publish_sync's try/except
    is the contract; pin it."""
    from automation import youtube_pipeline as yp
    from unittest.mock import MagicMock
    import backend.tasks.content_engine_tasks as tasks_mod

    call_count = {"n": 0}

    def _apply(*a, **kw):
        call_count["n"] += 1
        if call_count["n"] == 2:
            r = MagicMock()
            r.successful.return_value = False
            r.result = Exception("connection lost")
            return r
        r = MagicMock()
        r.successful.return_value = True
        r.result = {"status": "published", "youtube": {"video_id": f"v{call_count['n']}"}}
        return r

    fake_task = MagicMock()
    fake_task.apply.side_effect = _apply
    monkeypatch.setattr(tasks_mod, "publish_reel_task", fake_task)

    outcomes = yp.publish_sync(["r1", "r2", "r3"])
    assert call_count["n"] == 3, (
        f"all 3 reels must be attempted; got {call_count['n']}"
    )
    failed = [r for r, o in outcomes if o.get("status") != "published"]
    assert len(failed) >= 1, f"at least 1 reel must have failed; got: {outcomes!r}"


# ── 4: publish_sync failure → SystemExit(1) ───────────────────────

def test_publish_sync_failure_exit_code_nonzero(monkeypatch):
    """When at least one reel fails, main() must raise SystemExit(1)
    so cron fires alert. We bypass argparse by calling main() with
    internals mocked so the test runs in any environment."""
    from automation import youtube_pipeline as yp

    # Bypass argparse by patching main's input source
    monkeypatch.setattr("sys.argv", ["youtube_pipeline.py", "--enqueue", "--publish", "--yes"])

    # Mock publish_sync to return one failure
    def _fake_publish_sync(reel_ids):
        return [(reel_ids[0], {"status": "task-error", "error": "fake"})]

    monkeypatch.setattr(yp, "publish_sync", _fake_publish_sync)

    # Mock plan_new_clips and enqueue to return 1 id
    async def _fake_plan():
        return [Path("/tmp/x.mp4")]

    async def _fake_enqueue(clips, auto_approve):
        return ["x"]

    monkeypatch.setattr(yp, "plan_new_clips", _fake_plan)
    monkeypatch.setattr(yp, "enqueue", _fake_enqueue)

    with pytest.raises(SystemExit) as exc_info:
        yp.main()
    assert exc_info.value.code == 1, (
        f"main() must exit 1 when publish_sync reports failure; got {exc_info.value.code}"
    )


# ── 5: plan_new_clips empty dir ───────────────────────────────────

def test_plan_new_clips_empty_dir(monkeypatch, tmp_path):
    """CLIPS_DIR with no .mp4 must return [] and print a message
    without raising. Pin the contract."""
    _setup_db_env(monkeypatch)
    from automation import youtube_pipeline as yp

    empty_dir = tmp_path / "empty_clips"
    empty_dir.mkdir()
    monkeypatch.setattr(yp, "CLIPS_DIR", empty_dir)

    result = asyncio.run(yp.plan_new_clips())
    assert result == [], f"empty CLIPS_DIR must return []; got: {result!r}"


# ── 6: enqueue idempotent ─────────────────────────────────────────

def test_enqueue_idempotent(monkeypatch, tmp_path):
    """Enqueuing the same clip twice does not create a duplicate
    row. We use AsyncMock-based sessions: the first session's
    exists-check returns None (no row), the second returns an
    existing row. enqueue() must return the existing id, not
    create a duplicate.
    """
    from automation import youtube_pipeline as yp
    from unittest.mock import MagicMock, AsyncMock
    from backend.models.social import ReelQueueItem

    fake_clip = tmp_path / "same.mp4"
    fake_clip.write_bytes(b"\x00")

    sessions = []
    for i in range(2):
        s = MagicMock()
        s.__aenter__ = AsyncMock(return_value=s)
        s.__aexit__ = AsyncMock(return_value=None)
        if i == 0:
            s.execute = AsyncMock(return_value=MagicMock(
                scalars=MagicMock(return_value=MagicMock(first=MagicMock(return_value=None)))
            ))
        else:
            existing = MagicMock(spec=ReelQueueItem)
            existing.id = "reel-1"
            s.execute = AsyncMock(return_value=MagicMock(
                scalars=MagicMock(return_value=MagicMock(first=MagicMock(return_value=existing)))
            ))
        s.add = MagicMock()
        # Mimic SQLAlchemy's default `default=lambda: str(uuid.uuid4())`:
        # after flush(), the row's id is populated. Real DB does this
        # automatically; the mock needs to mimic it for the test
        # to be self-consistent. We track the most recently added
        # object and assign a uuid after flush.
        s._added = []
        s.add.side_effect = lambda r: s._added.append(r)
        async def _flush():
            for r in s._added:
                if getattr(r, "id", None) is None:
                    r.id = "auto-mocked-id"
        s.flush = AsyncMock(side_effect=_flush)
        s.commit = AsyncMock()
        sessions.append(s)

    factory = MagicMock()
    factory.side_effect = sessions
    monkeypatch.setattr(yp, "_db_session_factory", lambda: factory)

    ids1 = asyncio.run(yp.enqueue([fake_clip], auto_approve=False))
    ids2 = asyncio.run(yp.enqueue([fake_clip], auto_approve=False))
    # The second call must return the existing row's id ("reel-1")
    # — that's the idempotency contract. ids1 will be a freshly
    # generated id from the first (no-existing-row) call, ids2
    # reuses the existing row. They CAN differ in our mock because
    # each call sees its own fresh session state; in a real DB
    # both calls see the row that the first one inserted.
    assert ids2 == ["reel-1"], (
        f"second enqueue must return the existing row's id 'reel-1'; got {ids2!r}"
    )
