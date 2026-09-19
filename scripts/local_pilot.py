"""Local-only operator entry point for the controlled YouTube pilot.

This intentionally does not start Docker, Redis, a tunnel, or an unattended
upload scheduler. All state stays below ".local/youtube-private-pilot" and
the API binds to 127.0.0.1. A real upload still needs an observed
"publish --yes" invocation and valid OAuth credentials.

Typical use from the repository root:

    venv\\Scripts\\python.exe scripts\\local_pilot.py init
    venv\\Scripts\\python.exe scripts\\local_pilot.py serve
    venv\\Scripts\\python.exe scripts\\local_pilot.py queue --approve
    venv\\Scripts\\python.exe scripts\\local_pilot.py publish --yes

The operator credentials, if needed, live in the generated local-only
"pilot.env" file. It is deliberately outside Git and is never printed.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE_DIR = ROOT / ".local" / "youtube-private-pilot"
LOCAL_ENV_NAME = "pilot.env"
LOCAL_ASSET_DIR_NAME = "assets"
LOCAL_DB_NAME = "auto_post.db"
LOCAL_BACKUP_DIR_NAME = "backups"
DEFAULT_CAP = 4
DEFAULT_RETENTION_DAYS = 14

# These are the only values a local operator file may contribute. Safety
# invariants such as privacy, cap, state directory, local binding, and pilot
# mode are set below and cannot be relaxed through pilot.env.
OPERATOR_ENV_KEYS = frozenset(
    {
        "YOUTUBE_CLIENT_ID",
        "YOUTUBE_CLIENT_SECRET",
        "YOUTUBE_REFRESH_TOKEN",
        "YOUTUBE_CLIENT_SECRET_FILE",
        "YOUTUBE_REFRESH_TOKEN_FILE",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_PASSWORD_FILE",
        "SMTP_FROM",
        "SMTP_TO",
        "SMTP_USE_TLS",
    }
)

PILOT_ENV_TEMPLATE = """# Local-only credentials for the controlled YouTube pilot.
# This file is generated under .local/ and must never be committed or shared.
# Leave these empty until an observed private upload is intended. The OAuth
# token must be from a channel you control and include youtube.upload scope.
YOUTUBE_CLIENT_ID=
YOUTUBE_CLIENT_SECRET=
YOUTUBE_REFRESH_TOKEN=

# Optional operator alerts. Empty SMTP settings only disable email delivery;
# failures still appear in the command output and persisted pilot record.
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM=
SMTP_TO=
SMTP_USE_TLS=true
"""


class LocalPilotError(RuntimeError):
    """A local-only precondition is not met."""


def _state_dir(raw: str | None = None) -> Path:
    value = raw or os.environ.get("AUTO_POST_LOCAL_DIR") or str(DEFAULT_STATE_DIR)
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    return candidate.resolve(strict=False)


def _sqlite_dsn(path: Path) -> str:
    """Return a portable aiosqlite DSN for an absolute local path."""
    return f"sqlite+aiosqlite:///{path.resolve(strict=False).as_posix()}"


def _read_operator_env(path: Path, base: Mapping[str, str]) -> dict[str, str]:
    """Read the small allowlist of local credentials without shell expansion."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key not in OPERATOR_ENV_KEYS or key in base:
            continue
        value = value.strip().strip('"').strip("'")
        # The generated template intentionally starts with blank credential
        # fields. Empty values must not mask credentials supplied by .env.
        if not value:
            continue
        values[key] = value
    return values


def local_environment(state_dir: Path, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Build the process environment for every local-pilot child process.

    Explicit shell credentials win over pilot.env, but all pilot safety
    controls override both. In particular, a production .env cannot turn a
    local command into a public, broker-backed, or remotely reachable service.
    """
    source = dict(os.environ if base is None else base)
    env = dict(source)
    env.update(_read_operator_env(state_dir / LOCAL_ENV_NAME, source))

    asset_dir = state_dir / LOCAL_ASSET_DIR_NAME
    db_path = state_dir / LOCAL_DB_NAME
    env.update(
        {
            "ENV": "development",
            "DATABASE_URL": _sqlite_dsn(db_path),
            "PILOT_MODE": "true",
            "PILOT_TEST_ASSET_DIR": str(asset_dir.resolve(strict=False)),
            "YOUTUBE_PRIVACY_STATUS": "private",
            "YOUTUBE_DAILY_UPLOAD_CAP": str(DEFAULT_CAP),
            "PILOT_RETENTION_DAYS": str(DEFAULT_RETENTION_DAYS),
            "LOCAL_PILOT_BACKUP_RETENTION_DAYS": str(DEFAULT_RETENTION_DAYS),
            "PILOT_METADATA_MARKER": "AUTO-POST LOCAL PILOT",
            "REDIS_URL": "memory://",
            "CELERY_BROKER_URL": "memory://",
            "CELERY_RESULT_BACKEND": "cache+memory://",
            "CORS_ORIGINS": "http://127.0.0.1:5173,http://localhost:5173",
            "LOG_LEVEL": "INFO",
            # Local UI uses the development token issuer. Do not accidentally
            # inherit a production signing key from a parent shell or .env.
            # The API process is forced to 127.0.0.1 by serve_api().
            "JWT_SECRET": "",
            "JWT_SECRET_FILE": "",
        }
    )
    # A scheduler confirmation is valid only inside the dedicated production
    # container. Removing it makes a copied shell environment harmless here.
    env.pop("YOUTUBE_PIPELINE_CONFIRM_LIVE", None)
    return env


def ensure_layout(state_dir: Path) -> None:
    """Create the isolated local state layout and a non-secret credential stub."""
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / LOCAL_ASSET_DIR_NAME).mkdir(exist_ok=True)
    (state_dir / LOCAL_BACKUP_DIR_NAME).mkdir(exist_ok=True)
    env_file = state_dir / LOCAL_ENV_NAME
    if not env_file.exists():
        env_file.write_text(PILOT_ENV_TEMPLATE, encoding="utf-8")
        try:
            env_file.chmod(0o600)
        except OSError:
            # Windows does not implement POSIX mode bits. The file remains
            # local and Git-ignored; its ACL is owned by the local account.
            pass


def _run(command: list[str], *, env: Mapping[str, str], check: bool = False) -> int:
    result = subprocess.run(command, cwd=ROOT, env=dict(env), check=check)
    return result.returncode


def initialise(state_dir: Path, env: Mapping[str, str]) -> None:
    """Create/update the local SQLite schema without invoking Docker/Alembic."""
    ensure_layout(state_dir)
    _run([sys.executable, str(ROOT / "scripts" / "init_schema_sqlite.py")], env=env, check=True)


def _schema_status(db_path: Path) -> tuple[bool, int]:
    if not db_path.is_file():
        return False, 0
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(db_path)
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    except sqlite3.Error:
        return False, 0
    finally:
        if connection is not None:
            connection.close()
    return "pilot_uploads" in tables and "reels_queue" in tables, len(tables)


def print_status(state_dir: Path, env: Mapping[str, str]) -> int:
    """Print a no-secret, local-only readiness report."""
    db_path = state_dir / LOCAL_DB_NAME
    assets = state_dir / LOCAL_ASSET_DIR_NAME
    schema_ok, table_count = _schema_status(db_path)
    # Use Settings rather than raw variables so *_FILE credentials show the
    # same readiness result that the publish path will use.
    oauth_ready = _oauth_ready(env)

    print("Auto-Post local private-pilot status")
    print(f"state directory: {state_dir}")
    print(f"database: {db_path} ({'ready' if schema_ok else 'not initialized'})")
    print(f"schema tables: {table_count}")
    print(f"asset allowlist: {assets} ({'ready' if assets.is_dir() else 'missing'})")
    print("network: API is loopback-only (127.0.0.1); no tunnel is started")
    print(
        "controls: "
        f"pilot=true privacy=private cap={DEFAULT_CAP}/UTC-day retention={DEFAULT_RETENTION_DAYS}d"
    )
    print(f"YouTube OAuth: {'configured' if oauth_ready else 'not configured (live publish refused)'}")
    return 0 if schema_ok and assets.is_dir() else 1


def _oauth_ready(env: Mapping[str, str]) -> bool:
    """Resolve file-backed credentials with Settings in a clean child process."""
    probe = (
        "from backend.app.config import Settings; "
        "s = Settings(); "
        "raise SystemExit(0 if all((s.youtube_client_id, s.youtube_client_secret, "
        "s.youtube_refresh_token)) else 1)"
    )
    return _run([sys.executable, "-c", probe], env=env) == 0


def queue_assets(state_dir: Path, env: Mapping[str, str], *, approve: bool) -> int:
    """Persist assets below the dedicated root; approval stays an explicit flag."""
    initialise(state_dir, env)
    command = [sys.executable, str(ROOT / "automation" / "youtube_pipeline.py"), "--enqueue"]
    if approve:
        command.append("--auto-approve")
    return _run(command, env=env)


def publish_approved(state_dir: Path, env: Mapping[str, str], *, confirmed: bool) -> int:
    """Perform the sole live action, only after an observed --yes confirmation."""
    if not confirmed:
        raise LocalPilotError("REFUSED: local publishing requires publish --yes")
    initialise(state_dir, env)
    if not _oauth_ready(env):
        raise LocalPilotError(
            "REFUSED: configure the three YOUTUBE OAuth values in "
            f"{state_dir / LOCAL_ENV_NAME} before publish --yes"
        )
    command = [
        sys.executable,
        str(ROOT / "automation" / "youtube_pipeline.py"),
        "--publish",
        "--yes",
    ]
    return _run(command, env=env)


def _retention_days(env: Mapping[str, str]) -> int:
    raw = env.get("LOCAL_PILOT_BACKUP_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS))
    try:
        value = int(raw)
    except ValueError as exc:
        raise LocalPilotError("LOCAL_PILOT_BACKUP_RETENTION_DAYS must be an integer") from exc
    if value < 1:
        raise LocalPilotError("LOCAL_PILOT_BACKUP_RETENTION_DAYS must be at least 1")
    return value


def backup_local_database(state_dir: Path, env: Mapping[str, str]) -> Path:
    """Create an online SQLite backup and prune copies outside the retention window."""
    db_path = state_dir / LOCAL_DB_NAME
    if not db_path.is_file():
        raise LocalPilotError("REFUSED: run init before backing up the local database")
    backup_dir = state_dir / LOCAL_BACKUP_DIR_NAME
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    archive = backup_dir / f"auto-post-{timestamp}.sqlite3"

    source = sqlite3.connect(db_path)
    destination = sqlite3.connect(archive)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    if not archive.is_file() or archive.stat().st_size == 0:
        raise LocalPilotError("SQLite backup did not create a non-empty archive")

    cutoff = datetime.now(UTC) - timedelta(days=_retention_days(env))
    for candidate in backup_dir.glob("auto-post-*.sqlite3"):
        if candidate == archive:
            continue
        if datetime.fromtimestamp(candidate.stat().st_mtime, UTC) < cutoff:
            candidate.unlink()
    print(f"local backup complete: {archive}", flush=True)
    return archive


def restore_check(archive: Path, state_dir: Path) -> int:
    """Restore an archive into an isolated throwaway SQLite file and query it."""
    if not archive.is_file():
        raise LocalPilotError(f"backup not found: {archive}")
    drill = state_dir / f"restore-drill-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.db"
    source = sqlite3.connect(archive)
    destination = sqlite3.connect(drill)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    try:
        connection = sqlite3.connect(drill)
        try:
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot_uploads'"
            ).fetchone()
            if table is None:
                raise LocalPilotError("restore drill failed: pilot_uploads is missing")
            count = connection.execute("SELECT count(*) FROM pilot_uploads").fetchone()[0]
        finally:
            connection.close()
        print(f"restore drill passed: pilot_uploads readable (records={count})")
        return 0
    finally:
        drill.unlink(missing_ok=True)


def cleanup_expired(state_dir: Path, env: Mapping[str, str], *, confirmed: bool) -> int:
    """Run retention cleanup; it never creates or publishes an upload."""
    if not confirmed:
        raise LocalPilotError("REFUSED: retention cleanup requires cleanup --yes")
    initialise(state_dir, env)
    command = [
        sys.executable,
        "-c",
        (
            "import asyncio; "
            "from backend.app.tasks.pilot_cleanup import cleanup_expired_pilot_uploads; "
            "print('pilot records cleaned:', asyncio.run(cleanup_expired_pilot_uploads()))"
        ),
    ]
    result = _run(command, env=env)
    if result:
        return result

    db_path = state_dir / LOCAL_DB_NAME
    connection = sqlite3.connect(db_path)
    try:
        failed = connection.execute(
            "SELECT count(*) FROM pilot_uploads WHERE status = 'cleanup_failed'"
        ).fetchone()[0]
    finally:
        connection.close()
    if failed:
        print(f"cleanup completed with {failed} failed record(s); inspect pilot_uploads and alert logs")
        return 1
    return 0


def serve_api(state_dir: Path, env: Mapping[str, str], port: int) -> int:
    """Run only the local FastAPI process on the IPv4 loopback interface."""
    initialise(state_dir, env)
    api_env = dict(env)
    api_env["PORT"] = str(port)
    return _run(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=api_env,
    )


def serve_ui() -> int:
    """Run Vite on loopback after the operator has installed Bun dependencies."""
    bun = shutil.which("bun") or shutil.which("bun.exe")
    if not bun:
        raise LocalPilotError("Bun is required for the local UI; install Bun, then run bun install in frontend/")
    return subprocess.run(
        [bun, "run", "dev", "--", "--host", "127.0.0.1", "--strictPort"],
        cwd=ROOT / "frontend",
        check=False,
    ).returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Operate the local-only YouTube private pilot")
    parser.add_argument(
        "--state-dir",
        help="local state directory (default: .local/youtube-private-pilot; must not be shared)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create local state, credential template, and SQLite schema")
    commands.add_parser("status", help="show a no-secret local readiness report")
    commands.add_parser("plan", help="show allowlisted clips without changing the queue")
    queue = commands.add_parser("queue", help="enqueue allowlisted clips; add --approve for pilot-only approval")
    queue.add_argument("--approve", action="store_true", help="explicitly auto-approve allowlisted pilot assets")
    publish = commands.add_parser("publish", help="publish already approved rows to YouTube private")
    publish.add_argument("--yes", action="store_true", help="observed confirmation for the live YouTube action")
    commands.add_parser("backup", help="create a SQLite backup and retain 14 days")
    restore = commands.add_parser("restore-check", help="restore-read a backup into a disposable SQLite file")
    restore.add_argument("backup", type=Path, help="SQLite archive made by backup")
    cleanup = commands.add_parser("cleanup", help="delete expired private videos/assets/records")
    cleanup.add_argument("--yes", action="store_true", help="confirm the destructive retention action")
    maintenance = commands.add_parser("maintenance", help="backup then run confirmed retention cleanup; never uploads")
    maintenance.add_argument("--yes", action="store_true", help="required for retention cleanup")
    api = commands.add_parser("serve", help="run the API on 127.0.0.1 only")
    api.add_argument("--port", type=int, default=8000)
    commands.add_parser("ui", help="run the Vite UI on 127.0.0.1 (requires Bun)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    state_dir = _state_dir(args.state_dir)
    env = local_environment(state_dir)

    try:
        if args.command == "init":
            initialise(state_dir, env)
            return print_status(state_dir, env)
        if args.command == "status":
            return print_status(state_dir, env)
        if args.command == "plan":
            initialise(state_dir, env)
            return _run([sys.executable, str(ROOT / "automation" / "youtube_pipeline.py")], env=env)
        if args.command == "queue":
            return queue_assets(state_dir, env, approve=args.approve)
        if args.command == "publish":
            return publish_approved(state_dir, env, confirmed=args.yes)
        if args.command == "backup":
            initialise(state_dir, env)
            backup_local_database(state_dir, env)
            return 0
        if args.command == "restore-check":
            return restore_check(args.backup, state_dir)
        if args.command == "cleanup":
            return cleanup_expired(state_dir, env, confirmed=args.yes)
        if args.command == "maintenance":
            if not args.yes:
                raise LocalPilotError("REFUSED: maintenance requires maintenance --yes")
            initialise(state_dir, env)
            backup_local_database(state_dir, env)
            return cleanup_expired(state_dir, env, confirmed=True)
        if args.command == "serve":
            if not 1 <= args.port <= 65535:
                raise LocalPilotError("--port must be between 1 and 65535")
            return serve_api(state_dir, env, args.port)
        if args.command == "ui":
            return serve_ui()
    except (LocalPilotError, subprocess.CalledProcessError) as exc:
        from backend.content_engine_service import redact_exception_detail

        print(redact_exception_detail(exc), file=sys.stderr)
        return 1
    raise AssertionError(f"unhandled command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
