"""Alert on API or Celery worker health transitions in the production stack."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path


_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


def _api_check() -> None:
    url = os.getenv(
        "API_READY_URL",
        os.getenv("API_HEALTH_URL", "http://api:8000/readyz"),
    )
    with urllib.request.urlopen(url, timeout=8) as response:
        if response.status != 200:
            raise RuntimeError(f"unexpected HTTP status {response.status}")


def _worker_check() -> None:
    from backend.app.tasks.celery_app import celery_app

    replies = celery_app.control.inspect(timeout=8).ping()
    if not replies:
        raise RuntimeError("no Celery worker replied to ping")


def _video_analysis_worker_check() -> None:
    """Check the separate heavy-media worker when it is configured."""
    url = os.getenv("VIDEO_ANALYSIS_WORKER_URL", "").strip().rstrip("/")
    if not url:
        raise RuntimeError("VIDEO_ANALYSIS_WORKER_URL is not configured")
    token = os.getenv("VIDEO_ANALYSIS_WORKER_TOKEN", "")
    if not token:
        try:
            from backend.app.config import get_settings

            token = get_settings().video_analysis_worker_token
        except Exception:
            token = ""
    request = urllib.request.Request(url + "/healthz", headers={"x-worker-token": token})
    with urllib.request.urlopen(request, timeout=8) as response:
        if response.status != 200:
            raise RuntimeError(f"unexpected HTTP status {response.status}")


def _backup_check() -> None:
    if os.getenv("BACKUP_CHECK_ENABLED", "false").lower() not in {"1", "true", "yes"}:
        return
    backup_dir = Path(os.getenv("BACKUP_DIR", "/backups")).resolve()
    max_age = int(os.getenv("BACKUP_MAX_AGE_SECONDS", "172800"))
    if max_age < 1:
        raise RuntimeError("BACKUP_MAX_AGE_SECONDS must be at least 1")
    archives = [
        archive
        for archive in backup_dir.glob("auto-post-*.dump")
        if archive.is_file() and archive.stat().st_size > 0
    ]
    if not archives:
        raise RuntimeError(f"no backup archive in {backup_dir}")
    newest = max(archives, key=lambda archive: archive.stat().st_mtime)
    sidecar = newest.with_name(newest.name + ".sha256")
    if not sidecar.is_file():
        raise RuntimeError(f"backup checksum sidecar missing: {sidecar.name}")
    try:
        fields = sidecar.read_text(encoding="ascii").strip().split()
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(f"backup checksum sidecar unreadable: {sidecar.name}") from exc
    if len(fields) != 2 or fields[1].lstrip("*") != newest.name or len(fields[0]) != 64:
        raise RuntimeError(f"backup checksum sidecar invalid: {sidecar.name}")
    try:
        int(fields[0], 16)
    except ValueError as exc:
        raise RuntimeError(f"backup checksum sidecar invalid: {sidecar.name}") from exc
    actual = hashlib.sha256(newest.read_bytes()).hexdigest()
    if not hmac.compare_digest(actual, fields[0].lower()):
        raise RuntimeError(f"backup checksum mismatch: {newest.name}")
    age = max(0.0, time.time() - newest.stat().st_mtime)
    if age > max_age:
        raise RuntimeError(f"backup archive is stale: age_seconds={age:.0f}")


def _notify(subject: str, body: str) -> None:
    try:
        from backend.app.notifications import send_alert

        send_alert(subject, body)
    except Exception as exc:
        print(f"health-monitor notification error: {exc}", file=sys.stderr)


def run_once(previous: dict[str, bool]) -> bool:
    checks: dict[str, Callable[[], None]] = {
        "api": _api_check,
        "worker": _worker_check,
        "video_analysis_worker": _video_analysis_worker_check,
        "backup": _backup_check,
    }
    all_healthy = True
    for name, check in checks.items():
        try:
            check()
        except Exception as exc:
            all_healthy = False
            if previous.get(name, True):
                _notify(f"{name} health check failed", f"component={name} error={exc}")
            previous[name] = False
            print(f"health_check_failed component={name} error={exc}", file=sys.stderr)
        else:
            if not previous.get(name, True):
                _notify(f"{name} health recovered", f"component={name} is healthy again")
            previous[name] = True
    return all_healthy


def main() -> None:
    parser = argparse.ArgumentParser(description="Monitor Auto-Post API and worker health")
    parser.add_argument("--once", action="store_true")
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=int(os.getenv("HEALTH_MONITOR_INTERVAL_SECONDS", "60")),
    )
    args = parser.parse_args()
    if args.interval_seconds < 30:
        raise SystemExit("HEALTH_MONITOR_INTERVAL_SECONDS must be at least 30")
    previous: dict[str, bool] = {}
    while True:
        healthy = run_once(previous)
        if args.once:
            raise SystemExit(0 if healthy else 1)
        time.sleep(args.interval_seconds)


if __name__ == "__main__":
    main()
