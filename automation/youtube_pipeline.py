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
import inspect
from collections.abc import Mapping
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CLIPS_DIR = ROOT / "clips"



def _clips_dir() -> Path:
    """Use the mounted allowlist in pilot mode, otherwise preserve clips/."""
    from backend.app.config import get_settings

    if get_settings().pilot_mode:
        from backend.app.pilot import validate_pilot_configuration

        return validate_pilot_configuration()
    return CLIPS_DIR


def _load_db_env() -> None:
    """DATABASE_URL must be explicit — never silently fall back to sqlite here."""
    if not os.getenv("DATABASE_URL"):
        raise SystemExit(
            "DATABASE_URL is required; use an explicitly reviewed disposable or service DSN"
        )


def _resolve_pipeline_tenant(
    tenant_id: str | None,
    system_maintenance: bool,
) -> str | None:
    """Resolve an explicit caller tenant or an explicitly authorized system tenant."""
    from backend.app.config import get_settings, is_multi_tenant_mode
    from backend.app.tenant import require_task_tenant

    if tenant_id and system_maintenance:
        raise SystemExit("REFUSED: --tenant-id and --system-maintenance are mutually exclusive")
    if not is_multi_tenant_mode(get_settings()):
        if tenant_id:
            raise SystemExit("REFUSED: --tenant-id requires TENANT_MODE=multi")
        return None
    if tenant_id:
        return require_task_tenant(tenant_id)
    if system_maintenance:
        configured = str(get_settings().default_tenant_id or "").strip()
        if not configured:
            raise SystemExit("REFUSED: --system-maintenance requires DEFAULT_TENANT_ID")
        return require_task_tenant(configured)
    raise SystemExit(
        "REFUSED: multi-tenant YouTube work requires --tenant-id or "
        "--system-maintenance"
    )


def _tenant_clause(column, tenant_id: str | None):
    """Keep single-tenant NULL rows and multi-tenant rows in separate namespaces."""
    return column.is_(None) if tenant_id is None else column == tenant_id


def _ensure_pipeline_tenant(tenant_id: str | None) -> str | None:
    """Require direct callers to establish the same tenant boundary as the CLI."""
    return _resolve_pipeline_tenant(tenant_id, False)


def _safe_cli_error(value: Any) -> str:
    """Keep operator-visible failures stable while retaining safe categories."""
    text = str(value or "")
    lower = text.lower()
    if "invalid_grant" in lower:
        return "invalid_grant"
    if "quota" in lower or "dailylimit" in lower:
        return "quota_exceeded"
    from backend.content_engine_service import sanitize_persisted_error_text

    return sanitize_persisted_error_text(value, default_code="publish_failed")


_SAFE_OUTCOME_STATUSES = frozenset(
    {
        "published",
        "failed",
        "partial",
        "ready",
        "blocked",
        "manual_required",
        "task-error",
        "raised",
        "rate",
        "queued",
        "uploading",
        "pending",
        "success",
    }
)
_SAFE_PROVIDER_CATEGORIES = frozenset({"ok", "auth", "rate", "retry", "input", "unknown"})
_SAFE_PROVIDER_KEYS = frozenset(
    {"ok", "category", "http_status", "external_id", "id", "publish_id", "video_id", "idempotent", "privacyStatus"}
)


def _safe_pipeline_id(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text or len(text) > 255 or not text.isascii():
        return None
    if any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-" for char in text):
        return None
    return text


def _safe_provider_outcome(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    safe: dict[str, Any] = {}
    if "ok" in value:
        safe["ok"] = bool(value["ok"])
    category = value.get("category")
    if isinstance(category, str) and category.lower() in _SAFE_PROVIDER_CATEGORIES:
        safe["category"] = category.lower()
    status = value.get("http_status")
    if isinstance(status, int) and not isinstance(status, bool) and 100 <= status <= 599:
        safe["http_status"] = status
    for key in ("external_id", "id", "publish_id", "video_id"):
        safe_id = _safe_pipeline_id(value.get(key))
        if safe_id is not None:
            safe[key] = safe_id
    if "idempotent" in value:
        safe["idempotent"] = bool(value["idempotent"])
    if value.get("privacyStatus") in {"private", "public", "unlisted"}:
        safe["privacyStatus"] = value["privacyStatus"]
    return {key: safe[key] for key in safe if key in _SAFE_PROVIDER_KEYS}


def _safe_publish_outcome(value: Any) -> dict[str, Any]:
    """Serialize both successful and failed task results to safe operator data."""
    if not isinstance(value, dict):
        return {"status": "task-error", "error": _safe_cli_error(value)}
    raw_status = value.get("status")
    status = raw_status if isinstance(raw_status, str) and raw_status in _SAFE_OUTCOME_STATUSES else "task-error"
    safe: dict[str, Any] = {"status": status}
    if value.get("error") is not None:
        safe["error"] = _safe_cli_error(value.get("error"))
    if "retryable" in value:
        safe["retryable"] = bool(value["retryable"])
    for provider in ("ig", "fb", "tiktok", "youtube"):
        provider_value = _safe_provider_outcome(value.get(provider))
        if provider_value:
            safe[provider] = provider_value
    return safe


def _invoke_tenant_aware(function, *args, tenant_id: str | None):
    """Call tenant-aware production functions while preserving old test hooks."""
    try:
        parameters: Mapping[str, inspect.Parameter] = inspect.signature(function).parameters
    except (TypeError, ValueError):
        parameters = {}
    if "tenant_id" in parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    ):
        return function(*args, tenant_id=tenant_id)
    return function(*args)


def _db_session_factory():
    from backend.app.database import AsyncSessionLocal

    return AsyncSessionLocal


async def auto_fetch_stock_clips(topics: list[str]) -> list[Path]:
    """Download stock footage for ordinary development use only.

    Pilot assets must have explicit rights provenance and are never fetched
    from a stock provider by the scheduler.
    """
    from backend.app.config import get_settings

    if get_settings().pilot_mode:
        raise SystemExit("REFUSED: --auto-fetch is unavailable in PILOT_MODE")
    clips_dir = _clips_dir()
    existing = list(clips_dir.glob("*.mp4"))
    if existing:
        print(f"[fetch] {len(existing)} clip(s) already in {clips_dir}, skip")
        return []
    try:
        from backend.app.ai.stock_footage import fetch_clip
    except ImportError as exc:
        print(
            f"[fetch] stock_footage import failed ({_safe_cli_error(exc)}); skipping fetch"
        )
        return []

    downloaded: list[Path] = []
    for topic in topics:
        if not topic:
            continue
        print(f"[fetch] searching Pexels for '{topic}'...")
        try:
            path = fetch_clip(topic, clips_dir, min_duration_sec=10, orientation="portrait")
        except Exception as exc:
            print(f"[fetch] '{topic}' error: {_safe_cli_error(exc)}")
            path = None
        if path:
            downloaded.append(path)
            print(f"[fetch]   saved -> {path.name}")
        else:
            print(f"[fetch]   no clip for '{topic}' (no PEXELS_API_KEY or no match)")
    return downloaded


async def plan_new_clips(tenant_id: str | None = None) -> list[Path]:
    """Allowlisted clips that do not already have a persisted YouTube id."""
    tenant_id = _ensure_pipeline_tenant(tenant_id)
    from sqlalchemy import select

    from backend.models.social import ReelQueueItem

    clips_dir = _clips_dir()
    clips = sorted(path for path in clips_dir.glob("*.mp4") if path.is_file() and not path.is_symlink())
    if not clips:
        print(f"[plan] no .mp4 files in {clips_dir}")
        return []
    async with _db_session_factory()() as db:
        rows = (
            await db.execute(
                select(ReelQueueItem.clip_path).where(ReelQueueItem.youtube_video_id.is_not(None))
                .where(_tenant_clause(ReelQueueItem.tenant_id, tenant_id))
            )
        ).scalars().all()
        uploaded = {Path(item).name for item in rows}
    new = [path for path in clips if path.name not in uploaded]
    print(f"[plan] {len(clips)} clip(s), {len(new)} not yet on YouTube:")
    for path in new:
        print(f"   - {path.name} ({path.stat().st_size:,} bytes)")
    return new


async def enqueue(
    clips: list[Path],
    auto_approve: bool,
    tenant_id: str | None = None,
) -> list[str]:
    """Create idempotent rows; unattended approval is exclusive to pilot assets."""
    tenant_id = _ensure_pipeline_tenant(tenant_id)
    from sqlalchemy import select

    from backend.app.config import get_settings
    from backend.models.social import ReelQueueItem

    settings = get_settings()
    is_pilot = bool(settings.pilot_mode)
    if auto_approve and not is_pilot:
        raise SystemExit("REFUSED: --auto-approve is only permitted with PILOT_MODE=true")

    reel_ids: list[str] = []
    async with _db_session_factory()() as db:
        for path in clips:
            asset = path
            if is_pilot:
                from backend.app.pilot import allowed_asset_path

                asset = allowed_asset_path(path)
            exists = (
                await db.execute(
                    select(ReelQueueItem).where(
                        ReelQueueItem.clip_path == str(asset),
                        ReelQueueItem.youtube_video_id.is_(None),
                        _tenant_clause(ReelQueueItem.tenant_id, tenant_id),
                    )
                )
            ).scalars().first()
            if exists:
                row = exists
                print(f"[enqueue] reuse existing row {row.id} ({asset.name}, status={row.status})")
            else:
                caption = asset.stem.replace("-", " ").replace("_", " ")
                row = ReelQueueItem(
                    clip_path=str(asset),
                    caption=caption,
                    tenant_id=tenant_id,
                )
                db.add(row)
                await db.flush()
                print(f"[enqueue] created {row.id} ({asset.name}) status={row.status}")

            if is_pilot:
                from backend.app.pilot import create_pilot_record

                record = await create_pilot_record(
                    db,
                    reel_id=str(row.id),
                    source_asset=asset,
                    caption=row.caption,
                    tenant_id=tenant_id,
                )
                if auto_approve and record.status in ("created", "approved"):
                    previous = row.status
                    row.status = "ready"
                    row.error_message = None
                    record.status = "approved"
                    record.error_message = None
                    print(f"[approve] {row.id} {previous} -> ready (pilot asset)")
            elif auto_approve and row.status in ("pending", "failed"):
                # Kept for defensive completeness; the guard above means this
                # branch is never reachable outside a pilot.
                row.status = "ready"
                row.error_message = None
            await db.commit()
            reel_ids.append(str(row.id))
    return reel_ids


async def publish(
    reel_ids: list[str],
    tenant_id: str | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    """Run the REAL production task in-process (Celery .apply(), no broker)."""
    tenant_id = _ensure_pipeline_tenant(tenant_id)
    from backend.tasks.content_engine_tasks import publish_reel_task

    results: list[tuple[str, dict[str, Any]]] = []
    for rid in reel_ids:
        print(f"[publish] {rid} ...", flush=True)
        try:
            res = publish_reel_task.apply(
                kwargs={"reel_id": rid, "tenant_id": tenant_id}
            )
            raw_result: Any = res.result
            out: dict[str, Any] = (
                raw_result
                if res.successful() and isinstance(raw_result, dict)
                else {"status": "task-error", "error": _safe_cli_error(raw_result)}
            )
        except Exception as exc:  # task raised after marking row failed
            out = {"status": "raised", "error": _safe_cli_error(exc)}
        results.append((rid, out))
        youtube_result = out.get("youtube")
        video_id = youtube_result.get("video_id") if isinstance(youtube_result, dict) else None
        print(
            f"[publish] {rid} -> {out.get('status')}"
            + (f" video=https://youtu.be/{video_id}" if video_id else "")
        )
    return results


async def run(args, tenant_id: str | None = None) -> list[str]:
    """Returns list of reel_ids to publish.

    - If new clips exist: enqueue them, approve, return their IDs.
    - Always also include all existing rows with status='ready' (so a re-run
      picks up approved reels that haven't been published yet — recovery
      from quota errors or transient failures).
    """
    tenant_id = _ensure_pipeline_tenant(tenant_id)
    from sqlalchemy import select
    from backend.app.config import get_settings
    from backend.models.social import ReelQueueItem

    is_pilot = bool(get_settings().pilot_mode)
    clips = await _invoke_tenant_aware(plan_new_clips, tenant_id=tenant_id)
    # If --auto-fetch was passed and clips/ is empty, try downloading stock
    # footage first. Pilot mode rejects this before any third-party fetch.
    if args.auto_fetch and not clips:
        topics = [topic.strip() for topic in (args.fetch_topics or "").split(",") if topic.strip()]
        await auto_fetch_stock_clips(topics)
        clips = await _invoke_tenant_aware(plan_new_clips, tenant_id=tenant_id)
    ids: list[str] = []
    if args.enqueue and clips:
        ids = await _invoke_tenant_aware(
            enqueue, clips, args.auto_approve, tenant_id=tenant_id
        )
        from backend.app.database import engine

        await engine.dispose()

    # Never let a non-pilot ready row piggyback on the pilot scheduler.
    async with _db_session_factory()() as db:
        statement = select(ReelQueueItem.id).where(
            ReelQueueItem.status == "ready",
            ReelQueueItem.youtube_video_id.is_(None),
            _tenant_clause(ReelQueueItem.tenant_id, tenant_id),
        )
        if is_pilot:
            from backend.models.social import PilotUpload

            statement = statement.join(
                PilotUpload,
                PilotUpload.reel_id == ReelQueueItem.id,
            ).where(
                PilotUpload.status == "approved",
                _tenant_clause(PilotUpload.tenant_id, tenant_id),
            )
        ready = (await db.execute(statement)).scalars().all()
    ready_ids = [str(reel_id) for reel_id in ready if str(reel_id) not in ids]
    if ready_ids:
        print(f"[resume] {len(ready_ids)} already-ready reel(s) queued for publish")
        ids.extend(ready_ids)

    if not ids:
        print("[done] dry-run plan only - no new clips and no ready reels")
    return ids


def publish_sync(
    reel_ids: list[str],
    tenant_id: str | None = None,
) -> list[tuple[str, dict]]:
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
    tenant_id = _ensure_pipeline_tenant(tenant_id)
    from backend.tasks.content_engine_tasks import publish_reel_task

    results: list[tuple[str, dict]] = []
    for rid in reel_ids:
        print(f"[publish] {rid} ...", flush=True)
        try:
            res = publish_reel_task.apply(
                kwargs={"reel_id": rid, "tenant_id": tenant_id}
            )
            out = _safe_publish_outcome(res.result)
        except Exception as exc:  # task raised after marking row failed
            out = _safe_publish_outcome({"status": "raised", "error": exc})
        # Keep only a stable, operator-actionable hint after serialization.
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


def _scheduler_confirmation_allowed() -> bool:
    """Accept the non-interactive flag only inside a mounted pilot container."""
    if os.getenv("YOUTUBE_PIPELINE_CONFIRM_LIVE") != "1":
        return False
    from backend.app.config import get_settings

    if not get_settings().pilot_mode:
        return False
    try:
        from backend.app.pilot import validate_pilot_configuration

        validate_pilot_configuration()
    except Exception:
        return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Queue allowlisted clips for YouTube private pilot upload")
    parser.add_argument("--enqueue", action="store_true", help="create reels_queue rows for new clips")
    parser.add_argument("--auto-approve", action="store_true", help="approve only an allowlisted pilot asset")
    parser.add_argument("--publish", action="store_true", help="run the private YouTube upload (needs OAuth creds)")
    parser.add_argument(
        "--auto-fetch",
        action="store_true",
        help="development only: download stock footage when clips/ is empty",
    )
    parser.add_argument(
        "--fetch-topics",
        default="ai tools thai,coding laptop,technology abstract,workspace creative,modern office",
        help="comma-separated topics for --auto-fetch (needs PEXELS_API_KEY)",
    )
    parser.add_argument("--yes", action="store_true", help="confirm a manual --publish action")
    parser.add_argument("--tenant-id", default=None, help="explicit caller tenant in TENANT_MODE=multi")
    parser.add_argument(
        "--system-maintenance",
        action="store_true",
        help="use configured DEFAULT_TENANT_ID for explicit maintenance only",
    )
    args = parser.parse_args()

    _load_db_env()
    scheduler_confirmed = _scheduler_confirmation_allowed()
    if args.publish and not args.yes and not scheduler_confirmed:
        print(
            "REFUSED: --publish requires --yes, or YOUTUBE_PIPELINE_CONFIRM_LIVE=1 "
            "inside a mounted PILOT_MODE container.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    tenant_id = _resolve_pipeline_tenant(args.tenant_id, args.system_maintenance)
    reel_ids = asyncio.run(_invoke_tenant_aware(run, args, tenant_id=tenant_id))
    if not reel_ids or not args.publish:
        return
    outcomes = _invoke_tenant_aware(
        publish_sync, reel_ids, tenant_id=tenant_id
    )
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
