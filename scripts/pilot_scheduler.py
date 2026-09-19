"""Dedicated scheduler for the mounted private-YouTube pilot asset directory."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def run_once() -> int:
    # This must be the first meaningful operation: scheduler imports that can
    # touch DB, Redis, or provider code happen only after the shared guard.
    from backend.app.auth import validate_security_startup
    from backend.app.config import get_settings
    from backend.content_engine_service import redact_exception_detail, sanitize_audit_note

    settings = get_settings()
    validate_security_startup(settings)

    from backend.app.notifications import send_alert
    from backend.app.pilot import validate_pilot_configuration
    from automation import youtube_pipeline

    tenant_id = youtube_pipeline._resolve_pipeline_tenant(None, True)

    if not settings.pilot_mode:
        raise SystemExit("REFUSED: pilot scheduler requires PILOT_MODE=true")
    if os.getenv("YOUTUBE_PIPELINE_CONFIRM_LIVE") != "1":
        raise SystemExit("REFUSED: scheduler requires YOUTUBE_PIPELINE_CONFIRM_LIVE=1")
    validate_pilot_configuration()  # proves the asset mount is present

    args = SimpleNamespace(
        enqueue=True,
        auto_approve=True,
        auto_fetch=False,
        fetch_topics="",
    )
    reel_ids = asyncio.run(youtube_pipeline.run(args, tenant_id))
    outcomes = youtube_pipeline.publish_sync(reel_ids, tenant_id) if reel_ids else []
    failures = [(reel_id, result) for reel_id, result in outcomes if result.get("status") != "published"]
    if failures:
        send_alert(
            "pilot scheduler upload failure",
            "\n".join(
                sanitize_audit_note(
                    f"reel_id={reel_id} result={result}", max_length=800
                )
                or "pilot upload failed"
                for reel_id, result in failures
            ),
        )

    # The scheduler is the only pilot container with a writable asset mount,
    # so retention cleanup runs here instead of a general-purpose worker.
    try:
        from backend.app.tasks.pilot_cleanup import cleanup_expired_pilot_uploads

        asyncio.run(cleanup_expired_pilot_uploads(tenant_id=tenant_id))
    except Exception as exc:
        send_alert(
            "pilot scheduler cleanup failure",
            f"error={redact_exception_detail(exc)}",
        )
        return 1
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the allowlisted YouTube private-pilot scheduler")
    parser.add_argument("--once", action="store_true", help="run one cycle and exit")
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=int(os.getenv("PILOT_SCHEDULER_INTERVAL_SECONDS", "86400")),
        help="sleep period for service mode (default: 86400)",
    )
    args = parser.parse_args()
    if args.interval_seconds < 60:
        raise SystemExit("PILOT_SCHEDULER_INTERVAL_SECONDS must be at least 60")
    while True:
        rc = run_once()
        if args.once:
            raise SystemExit(rc)
        time.sleep(args.interval_seconds)


if __name__ == "__main__":
    main()
