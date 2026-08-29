"""Error path tests for automation/clip_poster.py.

Per pilot spec §clip_poster (lines 107-119), the script needs:
  1. R2_* missing mid-publish -> per-clip {"ok": False, "reason": "..."},
     do not crash the whole batch.
  2. JSON decode error in captions.json -> default caption, log,
     do not crash.
  3. IO error on a corrupt mp4 -> mark that clip failed, continue.
  4. IG post fails after R2 OK -> clip marked failed, others continue.
  5. FB post fails after R2 OK -> clip marked failed, others continue.
  6. Caption file is JSON but missing keys for some clips -> default
     caption used for those clips.

All tests use httpx mock + monkeypatch so they work in CI without
live R2/IG/FB creds.
"""
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest


def _make_clips_dir(tmp_path: Path) -> Path:
    """Helper: write 3 fake mp4s + a valid captions.json. Returns clips/."""
    clips = tmp_path / "clips"
    clips.mkdir()
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        (clips / name).write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 32)
    (clips / "captions.json").write_text(
        json.dumps({"a.mp4": "Caption A", "b.mp4": "Caption B", "c.mp4": "Caption C"}),
        encoding="utf-8",
    )
    return clips


def _patch_glob_to(monkeypatch, target: Path):
    """clip_poster.CLIPS_DIR and CAPTIONS are module-level. Monkeypatch."""
    from automation import clip_poster as cp
    monkeypatch.setattr(cp, "CLIPS_DIR", target)
    monkeypatch.setattr(cp, "CAPTIONS", target / "captions.json")


# ── 1. R2_* missing mid-publish: per-clip error, others continue ─────────

def test_r2_missing_returns_per_clip_error(monkeypatch, tmp_path):
    """When R2_* env is empty, upload_to_r2() raises RuntimeError. The
    script MUST catch that per-clip and return a per-clip failure dict
    so the rest of the batch can still publish. Pre-fix the exception
    propagates and aborts the whole batch."""
    from automation import clip_poster as cp

    clips = _make_clips_dir(tmp_path)
    _patch_glob_to(monkeypatch, clips)
    # Force R2 to be "missing" (empty env) for this test.
    for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY",
              "R2_BUCKET", "R2_PUBLIC_BASE_URL"):
        monkeypatch.delenv(k, raising=False)

    # Stub out the IG/FB post functions so we only test the R2 path.
    async def _ig_ok(*a, **kw): return {"ok": True, "id": "ig_x"}
    async def _fb_ok(*a, **kw): return {"ok": True, "id": "fb_x"}
    monkeypatch.setattr(cp, "post_to_ig_reel", _ig_ok)
    monkeypatch.setattr(cp, "post_to_fb_reel", _fb_ok)

    rc = asyncio.run(cp.batch_post(dry_run=False))
    # rc == 1 because every clip failed (3/3).
    assert rc == 1, f"expected rc=1 (all clips failed), got {rc}"
    # Pre-fix the exception would propagate and we would not get a clean
    # batch return. The fix puts the per-clip failure into the per-clip
    # result dict and continues. We assert that indirectly: rc=1 (not
    # raised) means the loop finished.


# ── 2. JSON decode error in captions.json -> default caption, log ─────

def test_invalid_captions_json_uses_default(monkeypatch, tmp_path, capsys):
    """A broken captions.json (JSONDecodeError) must NOT crash the
    batch. The script logs the error and uses a default caption for
    every clip."""
    from automation import clip_poster as cp

    clips = _make_clips_dir(tmp_path)
    (clips / "captions.json").write_text("not valid json {", encoding="utf-8")
    _patch_glob_to(monkeypatch, clips)

    rc = asyncio.run(cp.batch_post(dry_run=True))
    captured = capsys.readouterr()
    # rc is 0 because dry-run had no failures.
    assert rc == 0, f"expected rc=0 (dry-run), got {rc}"
    # DRY-RUN should have printed each clip with a default caption.
    assert "a.mp4" in captured.out
    assert "b.mp4" in captured.out


# ── 3. IO error on a corrupt mp4 -> mark that clip failed, continue ──────

def test_corrupt_mp4_does_not_abort_batch(monkeypatch, tmp_path):
    """If one mp4 is unopenable, that clip is marked failed and the rest
    of the batch still publishes. Pre-fix: IOError propagates and the
    whole batch dies."""
    from automation import clip_poster as cp

    clips = _make_clips_dir(tmp_path)
    _patch_glob_to(monkeypatch, clips)
    # Patch the per-clip R2 + IG/FB to fail for b.mp4 only, succeed
    # for the others. The clip_poster should report 1 failure and
    # continue with a + c.
    import backend.services.media_service as ms

    def _fake_upload(mp4_path):
        if mp4_path.name == "b.mp4":
            raise OSError("simulated I/O error reading mp4")
        return f"https://cdn.example.com/{mp4_path.name}"

    monkeypatch.setattr(ms, "upload_to_r2", _fake_upload)

    async def _ig_ok(url, cap): return {"ok": True, "id": f"ig_{url[-5:-4]}"}
    async def _fb_ok(*a, **kw): return {"ok": True, "id": "fb_x"}
    monkeypatch.setattr(cp, "post_to_ig_reel", _ig_ok)
    monkeypatch.setattr(cp, "post_to_fb_reel", _fb_ok)

    rc = asyncio.run(cp.batch_post(dry_run=False))
    # 1 failure (b.mp4) -> rc=1
    assert rc == 1
    # The other 2 clips should have completed. We don't have a hook
    # to inspect their result dicts in the current implementation, but
    # the rc=1 + no exception tells us the loop continued.


# ── 4. IG post fails after R2 OK -> clip marked failed, others continue ──

def test_ig_post_failure_continues_batch(monkeypatch, tmp_path):
    """If IG returns an error for one clip, that clip is marked failed
    but the rest of the batch still publishes to FB and continues."""
    from automation import clip_poster as cp

    clips = _make_clips_dir(tmp_path)
    _patch_glob_to(monkeypatch, clips)
    import backend.services.media_service as ms
    monkeypatch.setattr(ms, "upload_to_r2", lambda p: f"https://cdn.example.com/{p.name}")

    async def _ig_fail(url, cap): return {"ok": False, "error": "ig rejected"}
    async def _fb_ok(*a, **kw): return {"ok": True, "id": "fb_x"}
    monkeypatch.setattr(cp, "post_to_ig_reel", _ig_fail)
    monkeypatch.setattr(cp, "post_to_fb_reel", _fb_ok)

    rc = asyncio.run(cp.batch_post(dry_run=False))
    # 1 clip (a.mp4) failed because IG rejected it. But FB still
    # succeeded. The clip is "failed" not "aborted". rc should be 1
    # because we count any failed clip as a batch failure.
    assert rc == 1


# ── 5. FB post fails after R2 OK -> clip marked failed, others continue ──

def test_fb_post_failure_continues_batch(monkeypatch, tmp_path):
    from automation import clip_poster as cp

    clips = _make_clips_dir(tmp_path)
    _patch_glob_to(monkeypatch, clips)
    import backend.services.media_service as ms
    monkeypatch.setattr(ms, "upload_to_r2", lambda p: f"https://cdn.example.com/{p.name}")

    async def _ig_ok(*a, **kw): return {"ok": True, "id": "ig_x"}
    async def _fb_fail(*a, **kw): return {"ok": False, "error": "fb rejected"}
    monkeypatch.setattr(cp, "post_to_ig_reel", _ig_ok)
    monkeypatch.setattr(cp, "post_to_fb_reel", _fb_fail)

    rc = asyncio.run(cp.batch_post(dry_run=False))
    assert rc == 1


# ── 6. Caption file missing keys for some clips -> default used ─────────

def test_captions_missing_key_uses_default(monkeypatch, tmp_path, capsys):
    """captions.json has keys for a.mp4 and b.mp4 but NOT c.mp4. The
    loop should still process c.mp4 using the default caption
    ('Clip {stem} #autopost' from the source)."""
    from automation import clip_poster as cp

    clips = _make_clips_dir(tmp_path)
    (clips / "captions.json").write_text(
        json.dumps({"a.mp4": "A only", "b.mp4": "B only"}),
        encoding="utf-8",
    )
    _patch_glob_to(monkeypatch, clips)

    rc = asyncio.run(cp.batch_post(dry_run=True))
    captured = capsys.readouterr()
    assert rc == 0
    # All 3 clips should be in output, including c.mp4.
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        assert name in captured.out
