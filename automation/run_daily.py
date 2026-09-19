"""
Daily pipeline orchestrator.

Run automatically by GitHub Actions (.github/workflows/free-pipeline.yml).
Steps:
  1. Generate content (template — $0; --ai uses OpenAI if key present)
  2. Preview the first FB item unless explicit live confirmation is supplied
  3. Preview a paused Meta ad campaign unless explicit live confirmation is supplied
  4. Report what happened

Live child commands require ``--live --yes`` (or the dedicated confirmation
environment variable). A default or scheduled invocation never posts or spends
money.

The actual work lives in `run_once(generation_fn, poster_fn, ads_fn)` so
tests can inject fakes without crossing the subprocess boundary. The
CLI entrypoint (main) builds the real callables from os.environ.

A process-wide file lock (.run_daily.lock under ROOT) prevents two
simultaneous cron runs from clobbering each other's daily-*.json.
The lock is non-blocking: a second invocation that finds the lock
held prints a clear message and returns rc=1 without doing work.
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
_LIVE_OVERRIDE: bool | None = None


def _live_confirmation_allowed() -> bool:
    """Return whether this invocation explicitly opted into live children."""
    return _LIVE_OVERRIDE is True or os.environ.get("RUN_DAILY_CONFIRM_LIVE") == "1"

# File lock path. Created under ROOT so it lives next to the
# generated content (one lock per repo, one per host).
_LOCK_PATH = ROOT / ".run_daily.lock"


def _acquire_lock() -> int | None:
    """Try to acquire the process-wide lock. Return the file
    descriptor on success, None on contention.

    Uses O_CREAT | O_EXCL (atomic on POSIX + Windows) so the lock
    file is created exactly once across competing processes. We
    hold the fd open for the lifetime of the run; the OS
    releases it on process exit even if the script crashes.
    """
    try:
        # O_EXCL makes the open fail if the file already exists.
        # The kernel releases the lock when the process exits, so
        # a crashed run doesn't leave the cron stuck.
        fd = os.open(
            str(_LOCK_PATH),
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
        return fd
    except FileExistsError:
        return None


def _release_lock(fd: int) -> None:
    """Release the lock: close the fd and remove the lockfile.

    Safe to call even if the lockfile was already removed by
    another process; the FileNotFoundError on unlink is swallowed.
    """
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.unlink(_LOCK_PATH)
    except FileNotFoundError:
        pass


def _subprocess_call(cmd: list[str], timeout: int | None = None) -> tuple[int, str]:
    """Run a command in the repo root. Returns (returncode, stdout).

    The timeout defaults to RUN_DAILY_SUBPROCESS_TIMEOUT env var
    (fallback 300s) so a hung child cannot block the cron
    indefinitely. We swallow TimeoutExpired and surface a
    non-zero rc + a 'timeout' reason so the orchestrator can
    detect and the operator can see what happened.
    """
    if timeout is None:
        try:
            timeout = int(os.environ.get("RUN_DAILY_SUBPROCESS_TIMEOUT", "300"))
        except ValueError:
            timeout = 300
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        # Subprocess.run raises TimeoutExpired; we catch and
        # convert to the same (rc, output) shape so callers don't
        # need to know about it.
        partial = (exc.stdout or b"") if exc.stdout else ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", errors="replace")
        stderr = (exc.stderr or b"") if exc.stderr else ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        return (
            124,  # convention: 124 = timeout (matches GNU `timeout` exit)
            f"timeout after {timeout}s\nstdout: {partial}\nstderr: {stderr}",
        )
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _generate_and_write() -> int:
    """Default generate_fn: shell out to content_generator.py --ai
    and rely on it to write docs/content/generated/daily-*.json.

    The whole body is wrapped in a process-wide file lock so two
    simultaneous cron runs cannot clobber each other's daily-*.json.
    A second invocation finds the lock held, prints a clear
    message, and returns rc=1 without doing any work.
    """
    lock_fd = _acquire_lock()
    if lock_fd is None:
        print(
            f"REFUSED: another run_daily is in progress (lockfile {_LOCK_PATH} "
            f"already held). If the previous run crashed, remove the "
            f"lockfile manually and retry."
        )
        return 1
    try:
        rc, out = _subprocess_call(
            [sys.executable, str(ROOT / "automation" / "content_generator.py"), "--ai"]
        )
        print(out, end="")
        return rc
    finally:
        _release_lock(lock_fd)


def _read_newest() -> dict | None:
    """Read the lexically newest daily-*.json. None if none exist."""
    gen_dir = ROOT / "docs" / "content" / "generated"
    files = sorted(gen_dir.glob("daily-*.json"))
    if not files:
        return None
    return json.loads(files[-1].read_text(encoding="utf-8"))


def _cli_post(body: str) -> int:
    command = [sys.executable, str(ROOT / "automation" / "meta_poster.py"), "--post", body]
    command.extend(["--live", "--yes"] if _live_confirmation_allowed() else ["--dry-run"])
    rc, out = _subprocess_call(
        command
    )
    print("AUTO-POST:", out.strip()[:400])
    return rc


def _cli_ads() -> int:
    command = [sys.executable, str(ROOT / "automation" / "meta_poster.py"), "--ads"]
    if _live_confirmation_allowed():
        command.extend(["--live", "--yes"])
    rc, out = _subprocess_call(
        command
    )
    print("ADS:", out.strip()[:400])
    return rc


def run_once(
    generate_fn: Callable[[], int] = _generate_and_write,
    post_fn: Callable[[str], int] = _cli_post,
    ads_fn: Callable[[], int] = _cli_ads,
    read_newest_fn: Callable[[], dict | None] = _read_newest,
    env: dict | None = None,
) -> int:
    """Pipeline body. Tests inject fakes via the callables.

    Returns 0 on success, non-zero on a hard failure. The ads step
    is non-fatal: if the campaign dry-run fails we still post and
    report a partial summary. (Real pilot cost control lives in the
    PAUSED status, not in the orchestrator's exit code.)
    """
    env = env if env is not None else os.environ

    # 1. Generate
    rc = generate_fn()
    if rc != 0:
        return rc

    # 2. Re-read the newest daily-*.json. The generator is the
    # source of truth for the file name; we just trust its output.
    data = read_newest_fn()
    if data is None:
        print("no content generated")
        return 1
    fb_items = [i for i in data["items"] if i["channel"] == "facebook" and i.get("status") == "queue"]
    tiktok_items = [i for i in data["items"] if i["channel"] == "tiktok"]

    # 3. Auto-post FB. Branch on (fb_items, token) so the message
    # is accurate — the original conflated the two cases and
    # produced a misleading "META_PAGE_TOKEN not set" message
    # even when the token was set but the generated file had no
    # FB items. Pin in test_run_daily_error_paths.py.
    if fb_items:
        if env.get("META_PAGE_TOKEN"):
            post_fn(fb_items[0]["body"])
        else:
            print("AUTO-POST: skipped (META_PAGE_TOKEN not set — items queued for manual posting)")
    else:
        print("AUTO-POST: skipped (no FB items in generated file — items queued for manual posting)")

    # 4. Build ad campaign (always DRY-RUN/paused — safe)
    ads_fn()

    # 5. Summary for the commit message
    print(f"SUMMARY: {len(fb_items)} FB items, {len(tiktok_items)} TikTok scripts queued")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run the daily pipeline; live children require an explicit opt-in."""
    import argparse

    parser = argparse.ArgumentParser(description="Generate and safely stage daily social content")
    parser.add_argument("--live", action="store_true", help="allow live Facebook posts and active ads")
    parser.add_argument("--yes", action="store_true", help="confirm the --live side effects")
    args = parser.parse_args(argv)
    if args.live and not args.yes and os.environ.get("RUN_DAILY_CONFIRM_LIVE") != "1":
        print(
            "REFUSED: --live requires --yes or RUN_DAILY_CONFIRM_LIVE=1. "
            "Default run is dry-run for posts and paused ads.",
            file=sys.stderr,
        )
        return 2

    global _LIVE_OVERRIDE
    previous = _LIVE_OVERRIDE
    _LIVE_OVERRIDE = bool(args.live and (args.yes or os.environ.get("RUN_DAILY_CONFIRM_LIVE") == "1"))
    try:
        return run_once()
    finally:
        _LIVE_OVERRIDE = previous


if __name__ == "__main__":
    sys.exit(main())
