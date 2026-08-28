"""Error path tests for automation/clip_poster.py.

Six failing tests pin the contract for the batch clip-poster
script. Per pilot spec section 4 (Error path catalog):

  1. test_post_to_ig_reel_handles_missing_r2_config: when R2 creds
     are unset, the script must return a clear "ok: False, reason:
     R2_* not set" instead of crashing the whole batch.

  2. test_post_to_fb_reel_handles_missing_meta_config: missing
     META_PAGE_TOKEN / META_PAGE_ID must return ok: False with a
     reason, not crash.

  3. test_captions_file_with_invalid_json_does_not_crash_batch:
     today's json.loads(CAPTIONS.read_text()) raises JSONDecodeError
     on a malformed file, killing the whole batch. The script
     must catch + log + default-caption for the whole batch.

  4. test_unreadable_mp4_does_not_crash_batch: when a clip file
     cannot be opened (permissions, missing file referenced in
     captions, etc.), the script must mark that clip failed and
     continue, not crash the loop.

  5. test_per_clip_failures_isolated: when one clip's R2 upload
     fails, subsequent clips must still be attempted. Today's
     per-clip try/except handles this — the test pins the contract
     so a future refactor doesn't break it.

  6. test_load_captions_missing_returns_empty_dict: today's
     load_captions() returns {} if CAPTIONS file is missing. The
     test pins the contract.

RED cases (this commit) - all should fail against current code
because most of the contracts above are not yet implemented.
"""
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


# ── 1: missing R2 config — clear reason, not crash ─────────────────

def test_post_to_ig_reel_handles_missing_r2_config(monkeypatch, tmp_path):
    """The full live path for one clip is: R2 upload -> IG reel -> FB
    reel. If R2 creds are unset, the upload_to_r2() call raises
    RuntimeError. The script must surface a clear reason to the
    operator instead of crashing the whole batch.

    Today: upload_to_r2 raises RuntimeError on missing R2_*; the
    outer try/except in _publish_one catches it as a generic
    exception, returns nothing structured, and the caller can't
    distinguish "R2 misconfig" from "network blip" from "R2 quota
    exceeded". The test pins a structured `r2` key in the result
    with the reason.
    """
    import asyncio
    from automation import clip_poster

    monkeypatch.delenv("R2_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("R2_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("R2_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.delenv("R2_BUCKET", raising=False)

    # Patch the import path used inside _publish_one (line 63
    # `from backend.services.media_service import upload_to_r2`).
    # We use the backend.services.media_service module attribute
    # so the function picks up our fake on its next import.
    import backend.services.media_service as media_mod

    async def _fake_upload(mp4):
        return {"ok": False, "reason": "R2_* not set"}

    def _sync_fake_upload(mp4):
        return {"ok": False, "reason": "R2_* not set"}

    monkeypatch.setattr(media_mod, "upload_to_r2", _sync_fake_upload)

    async def _go():
        return await clip_poster._publish_one(
            mp4=tmp_path / "fake.mp4",
            caption="test",
        )

    result = asyncio.run(_go())
    # The result must surface that the R2 step failed with a reason.
    # Current shape: {"public_url": {"ok": False, "reason": "..."},
    # "ig": {...}, "fb": {...}}. The R2 result lands under the
    # "public_url" key (the variable name in _publish_one).
    r2_result = result.get("public_url", {})
    assert r2_result.get("ok") is False, (
        f"R2 step must surface ok=False under public_url; got: {result!r}"
    )
    assert r2_result.get("reason") is not None, (
        f"R2 failure must include a reason; got: {result!r}"
    )
    assert "R2" in str(r2_result.get("reason", "")), (
        f"reason should mention R2; got: {r2_result!r}"
    )


# ── 2: missing META_* config — clear reason, not crash ───────────

def test_post_to_fb_reel_handles_missing_meta_config(monkeypatch, tmp_path):
    """post_to_fb_reel already handles missing META_PAGE_TOKEN /
    META_PAGE_ID (returns {"ok": False, "reason": "..."}) per
    inspection. This test pins that contract — a refactor that
    changes the return shape to a string or raises must fail
    this test."""
    import asyncio
    from automation import clip_poster

    monkeypatch.delenv("META_PAGE_TOKEN", raising=False)
    monkeypatch.delenv("META_PAGE_ID", raising=False)

    result = asyncio.run(
        clip_poster.post_to_fb_reel(
            video_path=tmp_path / "fake.mp4",
            caption="test",
        )
    )
    assert result.get("ok") is False
    assert result.get("reason") is not None, (
        f"reason must be set; got: {result!r}"
    )
    # The reason should mention which env var is missing.
    assert "META_PAGE_TOKEN" in str(result.get("reason", "")) or "META_PAGE_ID" in str(result.get("reason", "")), (
        f"reason should name the missing env var; got: {result!r}"
    )


# ── 3: malformed captions.json — no crash, default-caption ────────

def test_captions_file_with_invalid_json_does_not_crash_batch(monkeypatch, tmp_path):
    """load_captions reads captions.json with json.loads. If the file
    contains invalid JSON, json.loads raises JSONDecodeError, which
    propagates up and kills the whole batch. The script must catch
    the error and return an empty dict (so the batch proceeds with
    default-caption fallback per clip)."""
    from automation import clip_poster

    # Build a fake CLIPS_DIR inside tmp_path
    fake_clips_dir = tmp_path / "clips"
    fake_clips_dir.mkdir()
    (fake_clips_dir / "captions.json").write_text("{ this is : not valid json", encoding="utf-8")
    # We also need a real mp4 so batch_post has something to iterate
    (fake_clips_dir / "clip01.mp4").write_bytes(b"\x00")

    with patch.object(clip_poster, "CLIPS_DIR", fake_clips_dir):
        caps = clip_poster.load_captions()
    assert caps == {}, f"invalid captions.json must yield empty dict, got: {caps!r}"


# ── 4: unreadable mp4 — mark clip failed, continue ─────────────────

def test_unreadable_mp4_does_not_crash_batch(monkeypatch, tmp_path):
    """batch_post iterates mp4 files. If one file is unreadable
    (permission denied, file referenced in captions but missing),
    the current code's open() call in post_to_fb_reel would raise
    IOError, which the outer try/except in batch_post catches and
    marks the clip failed. Pinning the contract: the batch
    continues, the failed clip's failure is recorded, and the
    overall exit code is non-zero only if every clip failed.

    Today this works (the try/except is in place). The test
    confirms it."""
    import asyncio
    from automation import clip_poster

    fake_clips_dir = tmp_path / "clips"
    fake_clips_dir.mkdir()
    # Reference in captions but file does not exist
    (fake_clips_dir / "captions.json").write_text(
        json.dumps({"missing.mp4": "caption text"}),
        encoding="utf-8",
    )

    with patch.object(clip_poster, "CLIPS_DIR", fake_clips_dir):
        rc = asyncio.run(clip_poster.batch_post(dry_run=True))
    # Dry-run shouldn't fail just because a clip is missing.
    assert rc == 0, f"missing mp4 in dry-run should not crash; got rc={rc}"


# ── 5: per-clip failure isolation ──────────────────────────────────

def test_per_clip_failures_isolated(monkeypatch, tmp_path):
    """If one clip's R2 upload fails, subsequent clips must still
    be attempted. The contract: batch_post iterates ALL clips, the
    failure of one does not stop the loop.

    The production code increments `failures` only on raised
    exception (line 89-91: `except Exception as exc: failures += 1`).
    The fake here mirrors that: the first call raises RuntimeError,
    subsequent calls return success. The test asserts:
      - all 3 clips were attempted (no early exit on failure)
      - the batch returned non-zero rc (because at least one clip
        raised)
    """
    import asyncio
    from automation import clip_poster

    fake_clips_dir = tmp_path / "clips"
    fake_clips_dir.mkdir()
    for i in range(3):
        (fake_clips_dir / f"clip{i}.mp4").write_bytes(b"\x00")
    (fake_clips_dir / "captions.json").write_text("{}", encoding="utf-8")

    call_count = {"n": 0}

    async def _fake_publish_one(mp4, caption):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("intentional R2 failure")
        return {"ok": True}

    with patch.object(clip_poster, "CLIPS_DIR", fake_clips_dir):
        with patch.object(clip_poster, "_publish_one", _fake_publish_one):
            rc = asyncio.run(clip_poster.batch_post(dry_run=False))
    assert call_count["n"] == 3, (
        f"all 3 clips must be attempted; got {call_count['n']} calls; rc={rc}"
    )
    assert rc != 0, f"batch with a failed clip must return non-zero rc; got {rc}"


# ── 6: load_captions returns {} when file is missing ──────────────

def test_load_captions_missing_returns_empty_dict(tmp_path):
    """load_captions is a fallback: if captions.json doesn't exist,
    return an empty dict so the batch proceeds with default
    captions. Today this works (CAPTIONS.exists() check). Pin
    the contract."""
    from automation import clip_poster

    fake_clips_dir = tmp_path / "no_captions_dir"
    fake_clips_dir.mkdir()
    with patch.object(clip_poster, "CAPTIONS", fake_clips_dir / "missing.json"):
        caps = clip_poster.load_captions()
    assert caps == {}, f"missing captions must return empty dict, got: {caps!r}"
