r"""YouTube upload pipeline — clips/*.mp4 -> reels_queue -> YouTube (real).

Production path reuses the API's own task code (_publish_reel via Celery .apply(),
which executes in-process — no broker needed) so locks/degradation/audit behave
exactly like the server flow.

Usage (PowerShell, from C:\auto-post):
    $env:DATABASE_URL="postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"
    .\venv\Scripts\python.exe automation\youtube_pipeline.py            # dry-run plan
    .\venv\Scripts\python.exe automation\youtube_pipeline.py --enqueue  # create DB rows
    .\venv\Scripts\python.exe automation\youtube_pipeline.py --enqueue --auto-approve --publish

Requires for the publish leg: YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET /
YOUTUBE_REFRESH_TOKEN (generate once via scripts\setup_youtube_oauth.py).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CLIPS_DIR = ROOT / "clips"


def _load_db_env() -> None:
    """DATABASE_URL must be explicit — never silently fall back to sqlite here."""
    if not os.getenv("DATABASE_URL"):
        raise SystemExit(
            "DATABASE_URL is required (e.g. postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post)"
        )


def _db_session_factory():
    from backend.app.database import AsyncSessionLocal

    return AsyncSessionLocal


async def auto_fetch_stock_clips(topics: list[str]) -> list[Path]:
    """Download stock footage for given topics if no .mp4 in CLIPS_DIR.

    Why: lets the pipeline run end-to-end with zero local content files.
    Operator seeds the topic list (e.g. "ai tools thai", "coding setup")
    and the pipeline downloads one clip per topic. Pexels free tier
    (200 req/hr, 20K/mo) is plenty for 3-5 topics/day.
    """
    import sys
    from pathlib import Path as _P
    _repo = _P(__file__).resolve().parent.parent
    if str(_repo) not in sys.path:
        sys.path.insert(0, str(_repo))

    existing = list(CLIPS_DIR.glob("*.mp4"))
    if existing:
        print(f"[fetch] {len(existing)} clip(s) already in {CLIPS_DIR}, skip")
        return []

    try:
        from backend.app.ai.stock_footage import fetch_clip
    except ImportError as exc:
        print(f"[fetch] stock_footage import failed ({exc}); skipping fetch")
        return []

    downloaded: list[Path] = []
    for topic in topics:
        if not topic:
            continue
        print(f"[fetch] searching Pexels for '{topic}'...")
        try:
            path = fetch_clip(topic, CLIPS_DIR, min_duration_sec=10, orientation="portrait")
        except Exception as exc:
            print(f"[fetch] '{topic}' error: {exc}")
            path = None
        if path:
            downloaded.append(path)
            print(f"[fetch]   saved -> {path.name}")
        else:
            print(f"[fetch]   no clip for '{topic}' (no PEXELS_API_KEY or no match)")
    return downloaded


async def plan_new_clips() -> list[Path]:
    """clips/*.mp4 that have no reels_queue row with a youtube_video_id yet."""
    from sqlalchemy import select

    from backend.models.social import ReelQueueItem

    clips = sorted(p for p in CLIPS_DIR.glob("*.mp4") if p.is_file())
    if not clips:
        print(f"[plan] no .mp4 files in {CLIPS_DIR}")
        return []
    async with _db_session_factory()() as db:
        rows = (
            await db.execute(
                select(ReelQueueItem.clip_path).where(ReelQueueItem.youtube_video_id.is_not(None))
            )
        ).scalars().all()
        uploaded = {Path(p).name for p in rows}
    new = [p for p in clips if p.name not in uploaded]
    print(f"[plan] {len(clips)} clip(s), {len(new)} not yet on YouTube:")
    for p in new:
        print(f"   - {p.name} ({p.stat().st_size:,} bytes)")
    return new


async def enqueue(clips: list[Path], auto_approve: bool) -> list[str]:
    from sqlalchemy import select

    from backend.models.social import ReelQueueItem

    reel_ids: list[str] = []
    async with _db_session_factory()() as db:
        for p in clips:
            exists = (
                await db.execute(
                    select(ReelQueueItem).where(
                        ReelQueueItem.clip_path.like(f"%{p.name.replace('_', '\\_')}%"),
                        ReelQueueItem.youtube_video_id.is_(None),
                    )
                )
            ).scalars().first()
            if exists:
                row = exists
                print(f"[enqueue] reuse existing row {row.id} ({p.name}, status={row.status})")
            else:
                caption = p.stem.replace("-", " ").replace("_", " ")
                row = ReelQueueItem(clip_path=str(p), caption=caption)
                db.add(row)
                await db.flush()
                print(f"[enqueue] created {row.id} ({p.name}) status={row.status}")
            if auto_approve and row.status in ("pending", "failed"):
                prev = row.status
                row.status = "ready"
                row.error_message = None
                print(f"[approve] {row.id} {prev} -> ready (--auto-approve retry)")
            await db.commit()
            reel_ids.append(row.id)
    return reel_ids


async def publish(reel_ids: list[str]) -> list[tuple[str, dict]]:
    """Run the REAL production task in-process (Celery .apply(), no broker)."""
    from backend.tasks.content_engine_tasks import publish_reel_task

    results: list[tuple[str, dict]] = []
    for rid in reel_ids:
        print(f"[publish] {rid} ...", flush=True)
        try:
            res = publish_reel_task.apply(kwargs={"reel_id": rid})
            out = res.result if res.successful() else {"status": "task-error", "error": str(res.result)}
        except Exception as exc:  # task raised after marking row failed
            out = {"status": "raised", "error": str(exc)[:200]}
        results.append((rid, out))
        print(f"[publish] {rid} -> {out.get('status')}"
              + (f" video=https://youtu.be/{out['youtube']['video_id']}" if out.get("youtube", {}).get("video_id") else ""))
    return results


async def run(args) -> list[str]:
    """Returns list of reel_ids to publish.

    - If new clips exist: enqueue them, approve, return their IDs.
    - Always also include all existing rows with status='ready' (so a re-run
      picks up approved reels that haven't been published yet — recovery
      from quota errors or transient failures).
    """
    from sqlalchemy import select
    from backend.models.social import ReelQueueItem

    clips = await plan_new_clips()
    # If --auto-fetch was passed and clips/ is empty, try downloading stock
    # footage first. Idempotent: if clips already exist, this is a no-op.
    if args.auto_fetch and not clips:
        topics = [t.strip() for t in (args.fetch_topics or "").split(",") if t.strip()]
        await auto_fetch_stock_clips(topics)
        clips = await plan_new_clips()  # re-plan with newly fetched clips
    ids: list[str] = []
    if args.enqueue and clips:
        ids = await enqueue(clips, args.auto_approve)
        from backend.app.database import engine
        await engine.dispose()

    # Also pick up any 'ready' reels that haven't been published yet
    # (so --publish on a re-run resumes pending work).
    async with _db_session_factory()() as db:
        ready = (await db.execute(
            select(ReelQueueItem.id).where(
                ReelQueueItem.status == "ready",
                ReelQueueItem.youtube_video_id.is_(None),
            )
        )).scalars().all()
    ready_ids = [r for r in ready if r not in ids]
    if ready_ids:
        print(f"[resume] {len(ready_ids)} already-ready reel(s) queued for publish")
        ids.extend(ready_ids)

    if not ids:
        print("[done] dry-run plan only - no new clips and no ready reels")
    return ids


def publish_sync(reel_ids: list[str]) -> list[tuple[str, dict]]:
    """Run the REAL production task in-process (Celery .apply(), no broker).
    MUST run outside any asyncio loop — execute_managed_async_task calls asyncio.run().

    Per pilot spec §youtube_pipeline (lines 121-132):
      - OAuth refresh token expired (invalid_grant) -> surface a clear
        error suggesting setup_youtube_oauth.py, exit non-zero.
      - YouTube quota exceeded (quotaExceeded / dailyLimitExceeded) ->
        same, surface and exit.
      - DB connection drop mid-publish -> catch, mark row failed,
        continue to next reel (don't abort the loop).
    """
    from backend.tasks.content_engine_tasks import publish_reel_task

    results: list[tuple[str, dict]] = []
    for rid in reel_ids:
        print(f"[publish] {rid} ...", flush=True)
        try:
            res = publish_reel_task.apply(kwargs={"reel_id": rid})
            if res.successful():
                out = res.result
            else:
                # Pass through the underlying failure dict so the
                # operator can grep on status="failed" / status="raised".
                # Pre-fix: {"status": "task-error", "error": <str>} lost
                # the inner status field (e.g. "invalid_grant" was
                # buried in str() and inaccessible to a status-key
                # grep).
                underlying = res.result
                if isinstance(underlying, dict) and "status" in underlying:
                    out = dict(underlying)
                else:
                    out = {"status": "task-error", "error": str(underlying)[:200]}
        except Exception as exc:  # task raised after marking row failed
            out = {"status": "raised", "error": str(exc)[:200]}
        # Spec: tag invalid_grant / quota so the operator gets a
        # grep-able string in the failure record. We surface the
        # raw error too so existing log lines still work.
        if "invalid_grant" in (out.get("error") or "").lower():
            out["hint"] = "re-run scripts/setup_youtube_oauth.py to refresh the token"
        elif "quota" in (out.get("error") or "").lower() or out.get("status") == "rate":
            out["hint"] = "YouTube daily quota exhausted; resume tomorrow or request a quota increase"
        results.append((rid, out))
        extra = ""
        if out.get("youtube", {}).get("video_id"):
            extra = f" video=https://youtu.be/{out['youtube']['video_id']}"
        elif out.get("hint"):
            extra = f" hint={out['hint']}"
        print(f"[publish] {rid} -> {out.get('status')}{extra}")
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description="Upload clips/ to YouTube via reels_queue pipeline")
    ap.add_argument("--enqueue", action="store_true", help="create reels_queue rows for new clips")
    ap.add_argument("--auto-approve", action="store_true", help="pending -> ready without human approval")
    ap.add_argument("--publish", action="store_true", help="run the real upload (needs OAuth creds)")
    ap.add_argument(
        "--auto-fetch",
        action="store_true",
        help="download stock footage from Pexels for the --fetch-topics list (or default topics) when clips/ is empty",
    )
    ap.add_argument(
        "--fetch-topics",
        default="ai tools thai,coding laptop,technology abstract,workspace creative,modern office",
        help="comma-separated topics for --auto-fetch (uses Pexels API; needs PEXELS_API_KEY)",
    )
    # --publish uploads the reel bytes to YouTube via OAuth and
    # creates a public video. Require explicit --yes (or the
    # matching env var) so a misconfigured cron or shell typo can't
    # silently ship a half-edited clip. Same shape as the meta_poster
    # and clip_poster confirm gates (see commit 1c27972).
    ap.add_argument(
        "--auto-fetch",
        action="store_true",
        help="download stock footage from Pexels for the --fetch-topics list (or default topics) when clips/ is empty",
    )
    ap.add_argument(
        "--fetch-topics",
        default="ai tools thai,coding laptop,technology abstract,workspace creative,modern office",
        help="comma-separated topics for --auto-fetch (uses Pexels API; needs PEXELS_API_KEY)",
    )
    ap.add_argument(
        "--yes",
        action="store_true",
        help="confirm --publish actions (required for any non-dry-run)",
    )
    args = ap.parse_args()

    _load_db_env()

    if args.publish and not args.yes and not os.environ.get("YOUTUBE_PIPELINE_CONFIRM_LIVE"):
        print(
            "REFUSED: --publish requires --yes or YOUTUBE_PIPELINE_CONFIRM_LIVE=1. "
            "Re-run with --yes to confirm (this call uploads to YouTube).",
            file=sys.stderr,
        )
        raise SystemExit(2)

    reel_ids = asyncio.run(run(args))
    if not reel_ids or not args.publish:
        return
    outcomes = publish_sync(reel_ids)
    failed = [rid for rid, o in outcomes if o.get("status") != "published"]
    if failed:
        # Spec: 'exit non-zero on first occurrence so cron fires alert'.
        # We list the failing reel ids and the hint we attached in
        # publish_sync so the operator knows whether to re-run
        # setup_youtube_oauth (invalid_grant) or wait until tomorrow
        # (quota).
        for rid, o in outcomes:
            if o.get("status") != "published":
                hint = o.get("hint", "")
                print(f"FAIL {rid} status={o.get('status')} hint={hint}",
                      file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
