"""Health check for auto-post monetization v1.

Verifies:
1. Backend HTTP server is up
2. Database is reachable and key tables exist
3. PLACEHOLDER affiliate program exists
4. Funnel events endpoint responds
5. /go/<slug> redirect works

Returns exit 0 if all green, 1 if any check fails.

Usage:
    DATABASE_URL=postgresql+asyncpg://... python automation/health_check.py
    DATABASE_URL_FILE=/run/secrets/database_url python automation/health_check.py
    # OR via HTTP:
    # (no HTTP endpoint yet; the script is for cron / scheduler only)
"""
import asyncio
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path


REQUIRED_TABLES = (
    "funnel_events",
    "processed_stripe_events",
    "revenue_snapshots",
    "affiliate_programs",
    "affiliate_clicks",
    "reels_queue",
    "video_analysis_jobs",
)

REPO = Path(__file__).resolve().parent.parent
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
EXPECTED_ALEMBIC_HEAD = "0011_funnel_and_stripe_events"

RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RESET = "\033[0m"


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = f"{GREEN}OK{RESET}" if ok else f"{RED}FAIL{RESET}"
    print(f"  [{icon}] {label}{(' - ' + detail) if detail else ''}")
    return ok


def _resolve_database_url() -> str:
    """Resolve DATABASE_URL, then DATABASE_URL_FILE, without exposing values."""
    direct = os.environ.get("DATABASE_URL", "").strip()
    if direct:
        return direct
    secret_path = os.environ.get("DATABASE_URL_FILE", "").strip()
    if secret_path:
        try:
            with open(secret_path, encoding="utf-8") as handle:
                return handle.read().strip()
        except OSError:
            pass
    return ""


def _url_scheme(database_url: str) -> str:
    return database_url.partition("://")[0].lower()


def _is_postgres_url(database_url: str) -> bool:
    return _url_scheme(database_url).split("+", 1)[0] in {"postgres", "postgresql"}


def _postgres_dsn(database_url: str) -> str:
    """Convert SQLAlchemy's asyncpg scheme to an asyncpg-compatible DSN."""
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1).replace(
        "postgres+asyncpg://", "postgresql://", 1
    )


def _sqlite_path(database_url: str, fallback: Path) -> Path:
    """Map a sqlite SQLAlchemy URL to a filesystem path."""
    if not database_url:
        return fallback
    marker = ":///"
    if marker not in database_url:
        return fallback
    raw_path = database_url.split(marker, 1)[1].split("?", 1)[0]
    if raw_path.startswith("./"):
        return REPO / raw_path[2:]
    return Path(raw_path)


def check_server(base_url: str) -> bool:
    print("Backend HTTP server:")
    try:
        with urllib.request.urlopen(f"{base_url}/api/v1/content/stats", timeout=5) as resp:
            data = json.loads(resp.read())
            return check(
                "GET /api/v1/content/stats",
                resp.status == 200,
                f"revenue_30d={data.get('revenue_30d')}, active_programs={data.get('active_affiliate_programs')}",
            )
    except (urllib.error.URLError, ConnectionError, ValueError) as e:
        return check("GET /api/v1/content/stats", False, type(e).__name__)


def _check_sqlite_database(db_path: Path) -> bool:
    print("\nDatabase (SQLite):")
    if not db_path.exists():
        return check(f"DB exists at {db_path}", False, "file not found")
    con = None
    try:
        con = sqlite3.connect(str(db_path))
        cur = con.cursor()
        all_ok = True
        for table in REQUIRED_TABLES:
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            n = cur.fetchone()[0]
            all_ok &= check(f"table '{table}'", True, f"{n} rows")
        # Check PLACEHOLDER affiliate
        cur.execute("SELECT slug, status FROM affiliate_programs WHERE slug = 'test-slug'")
        row = cur.fetchone()
        all_ok &= check(
            "PLACEHOLDER test-slug",
            row is not None and row[1] == "active",
            f"status={row[1] if row else 'MISSING'}",
        )
        return all_ok
    except sqlite3.Error as e:
        return check("SQLite query", False, type(e).__name__)
    finally:
        if con is not None:
            con.close()


async def _check_postgres_database(database_url: str) -> bool:
    """Check the configured PostgreSQL database, not the legacy SQLite file."""
    print("\nDatabase (PostgreSQL):")
    try:
        import asyncpg
    except ImportError:
        return check("PostgreSQL driver", False, "asyncpg is not installed")

    try:
        con = await asyncpg.connect(dsn=_postgres_dsn(database_url), timeout=5)
    except Exception as exc:  # asyncpg exposes several connection exceptions
        return check("PostgreSQL connection", False, type(exc).__name__)

    try:
        check("PostgreSQL connection", True, "connected")
        rows = await con.fetch(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = ANY($1::text[])",
            [*REQUIRED_TABLES, "alembic_version"],
        )
        existing = {row["table_name"] for row in rows}
        all_ok = True
        for table in REQUIRED_TABLES:
            if table not in existing:
                all_ok &= check(f"table '{table}'", False, "missing")
                continue
            n = await con.fetchval(f'SELECT COUNT(*) FROM public."{table}"')
            all_ok &= check(f"table '{table}'", True, f"{n} rows")

        if "affiliate_programs" in existing:
            row = await con.fetchrow(
                "SELECT status FROM public.affiliate_programs WHERE slug = $1",
                "test-slug",
            )
            all_ok &= check(
                "PLACEHOLDER test-slug",
                row is not None and row["status"] == "active",
                f"status={row['status'] if row else 'MISSING'}",
            )
        else:
            all_ok &= check("PLACEHOLDER test-slug", False, "affiliate_programs missing")

        if "alembic_version" in existing:
            revision = await con.fetchval(
                "SELECT version_num FROM public.alembic_version LIMIT 1"
            )
            all_ok &= check(
                "Alembic head",
                revision == EXPECTED_ALEMBIC_HEAD,
                f"revision={revision or 'MISSING'}",
            )
        else:
            all_ok &= check("Alembic head", False, "alembic_version missing")
        return all_ok
    except Exception as exc:  # keep health output actionable but secret-free
        return check("PostgreSQL query", False, type(exc).__name__)
    finally:
        await con.close()


def check_database(db_path: Path | None = None) -> bool:
    """Check the configured DATABASE_URL; never silently inspect auto_post.db."""
    database_url = _resolve_database_url()
    if not database_url:
        print("\nDatabase:")
        return check("DATABASE_URL", False, "not set")
    if _is_postgres_url(database_url):
        return asyncio.run(_check_postgres_database(database_url))
    scheme = _url_scheme(database_url)
    if scheme not in {"sqlite", "sqlite+aiosqlite"}:
        print("\nDatabase:")
        return check("DATABASE_URL", False, f"unsupported scheme={scheme or 'unknown'}")
    return _check_sqlite_database(_sqlite_path(database_url, db_path or REPO / "auto_post.db"))


def check_endpoints(base_url: str) -> bool:
    print("\nEndpoints:")
    all_ok = True
    # /funnel/events with dummy payload
    try:
        payload = json.dumps({
            "organization_id": "00000000-0000-0000-0000-000000000001",
            "event_type": "health_check",
            "metadata_json": {"source": "health_check"},
        }).encode()
        req = urllib.request.Request(
            f"{base_url}/api/v1/funnel/events",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            all_ok &= check("POST /funnel/events", resp.status == 200, f"HTTP {resp.status}")
    except (urllib.error.URLError, ConnectionError) as e:
        all_ok &= check("POST /funnel/events", False, type(e).__name__)
    # /go/test-slug — disable redirect following to see the 302 itself
    try:
        req = urllib.request.Request(f"{base_url}/go/test-slug", method="GET")
        # HTTPRedirectHandler with no follow — monkeypatch via custom opener
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        resp = opener.open(req, timeout=5)
        all_ok &= check("GET /go/test-slug", resp.status == 302, f"HTTP {resp.status}, Location={resp.headers.get('Location')}")
    except urllib.error.HTTPError as e:
        # 302 becomes HTTPError when not following
        all_ok &= check("GET /go/test-slug", e.code == 302, f"HTTP {e.code}, Location={e.headers.get('Location')}")
    except (urllib.error.URLError, ConnectionError) as e:
        all_ok &= check("GET /go/test-slug", False, type(e).__name__)
    return all_ok


def main() -> int:
    base_url = os.environ.get("AUTO_POST_BASE_URL", DEFAULT_BASE_URL)
    print(f"Health check: {base_url}\n")
    ok = check_server(base_url) and check_database() and check_endpoints(base_url)
    print()
    if ok:
        print(f"{GREEN}ALL GREEN{RESET}")
        return 0
    else:
        print(f"{RED}SOMETHING FAILED{RESET}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
