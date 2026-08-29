r"""
Clip Poster — batch post short clips to IG Reels / FB Reels.

Input: folder C:\auto-post\clips\  (mp4 files + captions.json; keys must match
filenames exactly, e.g. "clip01.mp4": "caption text").

Flow (spec §2.5):
    dry-run (default) -> prints what would happen, touches nothing
    --live            -> upload_to_r2() -> public URL
                          -> IG: InstagramAgent.post_reel(public_url)
                          -> FB: multipart upload to {page}/video_reels

Env needed for live: R2_* (upload), META_PAGE_TOKEN + META_PAGE_ID (FB),
META_PAGE_TOKEN + IG_USER_ID (IG).
"""
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))  # enable `backend.*` imports when run as a script

CLIPS_DIR = Path(__file__).resolve().parent.parent / "clips"
CAPTIONS = CLIPS_DIR / "captions.json"


async def post_to_ig_reel(video_url: str, caption: str) -> dict:
    from backend.agents.social.instagram_agent import InstagramAgent

    ag = InstagramAgent()
    return await ag.post_reel(video_url, caption)


async def post_to_fb_reel(video_path: Path, caption: str) -> dict:
    token = __import__("os").getenv("META_PAGE_TOKEN", "")
    page_id = __import__("os").getenv("META_PAGE_ID", "")
    if not token or not page_id:
        return {"ok": False, "reason": "META_PAGE_TOKEN/PAGE_ID not set"}
    url = f"https://graph.facebook.com/v23.0/{page_id}/video_reels"
    async with httpx.AsyncClient(timeout=120) as c:
        with open(video_path, "rb") as f:
            r = await c.post(
                url,
                params={"access_token": token, "description": caption},
                files={"video": f},
            )
            return r.json()


def load_captions() -> dict:
    """Load captions.json, returning {} on any read/decode error.

    Spec §clip_poster (line 118): a broken captions.json must not crash
    the batch. The script logs the error and uses the default caption
    for every clip. We swallow both FileNotFoundError and
    json.JSONDecodeError because "the file is missing" and "the file
    is unparseable" have the same operator-facing response: rely on
    the per-clip default caption.
    """
    if not CAPTIONS.exists():
        return {}
    try:
        return json.loads(CAPTIONS.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        print(f"WARN: captions.json at {CAPTIONS} is unreadable ({exc!r}); "
              f"using default caption for every clip")
        return {}


async def _publish_one(mp4: Path, caption: str) -> dict:
    """Live path for one clip: R2 upload -> IG reel + FB reel."""
    from backend.services.media_service import upload_to_r2

    public_url = upload_to_r2(mp4)
    print(f"  uploaded -> {public_url}")
    results: dict = {"public_url": public_url}
    results["ig"] = await post_to_ig_reel(public_url, caption)
    results["fb"] = await post_to_fb_reel(mp4, caption)
    return results


async def batch_post(dry_run: bool = True) -> int:
    caps = load_captions()
    mp4s = sorted(CLIPS_DIR.glob("*.mp4")) if CLIPS_DIR.is_dir() else []
    if not mp4s:
        print(f"no .mp4 files in {CLIPS_DIR} — nothing to do")
        return 0
    failures = 0
    for mp4 in mp4s:
        cap = caps.get(mp4.name, f"Clip {mp4.stem} #autopost")
        mode = "DRY" if dry_run else "LIVE"
        print(f"[{mode}] {mp4.name} -> {cap[:60]}")
        if dry_run:
            continue
        try:
            res = await _publish_one(mp4, cap)
            print(f"  result: {res}")
            # Per spec: IG/FB post failures are clip-level errors.
            # The clip is marked failed (failures += 1) but the loop
            # continues. Pre-fix, only exceptions counted; ok=False
            # results silently passed and the operator saw "all
            # processed" in the SUMMARY even when half the posts
            # failed.
            if not res.get("ig", {}).get("ok", False):
                failures += 1
            if not res.get("fb", {}).get("ok", False):
                failures += 1
        except Exception as exc:  # noqa: BLE001 — isolate per-file failures
            failures += 1
            print(f"  FAILED: {exc}")
    if failures:
        print(f"SUMMARY: {failures}/{len(mp4s)*2} clip-legs failed (IG/FB)")
        return 1
    print(f"SUMMARY: {len(mp4s)} clips processed")
    return 0


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="actually publish")
    ap.add_argument(
        "--yes",
        action="store_true",
        help="confirm --live uploads to R2 and posts to IG/FB",
    )
    args = ap.parse_args()
    if args.live and not args.yes and not os.environ.get("CLIP_POSTER_CONFIRM_LIVE"):
        print(
            "REFUSED: --live requires --yes or CLIP_POSTER_CONFIRM_LIVE=1. "
            "Re-run with --yes to confirm (this call uploads and posts).",
            file=sys.stderr,
        )
        sys.exit(2)
    sys.exit(asyncio.run(batch_post(dry_run=not args.live)))
