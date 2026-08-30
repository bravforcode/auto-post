"""Health check for auto-post monetization v1.

Verifies:
1. Backend HTTP server is up
2. Database is reachable and key tables exist
3. PLACEHOLDER affiliate program exists
4. Funnel events endpoint responds
5. /go/<slug> redirect works

Returns exit 0 if all green, 1 if any check fails.

Usage:
    python automation/health_check.py
    # OR via HTTP:
    # (no HTTP endpoint yet; the script is for cron / scheduler only)
"""
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_DB = REPO / "auto_post.db"

RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RESET = "\033[0m"


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = f"{GREEN}OK{RESET}" if ok else f"{RED}FAIL{RESET}"
    print(f"  [{icon}] {label}{(' - ' + detail) if detail else ''}")
    return ok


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
    except (urllib.error.URLError, ConnectionError) as e:
        return check("GET /api/v1/content/stats", False, str(e))


def check_database(db_path: Path) -> bool:
    print("\nDatabase:")
    if not db_path.exists():
        return check(f"DB exists at {db_path}", False, "file not found")
    try:
        con = sqlite3.connect(str(db_path))
        cur = con.cursor()
        # Check key v1 tables
        required = ("funnel_events", "processed_stripe_events", "revenue_snapshots", "affiliate_programs", "affiliate_clicks", "reels_queue")
        all_ok = True
        for table in required:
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
        con.close()
        return all_ok
    except sqlite3.Error as e:
        return check("DB query", False, str(e))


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
        all_ok &= check("POST /funnel/events", False, str(e))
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
        all_ok &= check("GET /go/test-slug", False, str(e))
    return all_ok


def main() -> int:
    base_url = os.environ.get("AUTO_POST_BASE_URL", DEFAULT_BASE_URL)
    db_path = Path(os.environ.get("AUTO_POST_DB", str(DEFAULT_DB)))
    print(f"Health check: {base_url}\n")
    ok = check_server(base_url) and check_database(db_path) and check_endpoints(base_url)
    print()
    if ok:
        print(f"{GREEN}ALL GREEN{RESET}")
        return 0
    else:
        print(f"{RED}SOMETHING FAILED{RESET}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
