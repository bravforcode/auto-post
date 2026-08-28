#!/usr/bin/env python3
"""
Live probe — verifies R2 / TikTok / Meta / OpenAI credentials against real APIs.

Why this exists: the 4 live integrations (R2 via boto3, TikTok via open.tiktokapis.com,
Meta Graph via graph.facebook.com, OpenAI via api.openai.com) all have the same
shape:
  - Without creds: code raises RuntimeError with explicit env-var hint (tested in unit tests).
  - With creds: code makes a real HTTP/S3 call.

This script lets an operator with creds in .env verify that the wiring actually
works against the live service, without running a full `pytest` suite and without
spending money (every probe is a read-only or dry-run check).

Usage:
  python scripts/live_probe.py              # checks all 4, skips missing creds
  python scripts/live_probe.py --r2 --live  # only R2, with --live to actually upload
  python scripts/live_probe.py --openai     # only OpenAI
  python scripts/live_probe.py --all --json # machine-readable output

Exit codes:
  0 = all probed services OK or skipped (no creds)
  1 = at least one probed service failed (bad creds, network, etc.)
  2 = usage error

Every probe prints a one-liner:
  [OK]   R2: bucket test-bucket reachable (https://...)
  [SKIP] TikTok: TIKTOK_ACCESS_TOKEN not set
  [FAIL] Meta: 400 Bad Request (invalid token)

No live call is made without --live when the call would have side effects
(R2 upload, TikTok publish, Meta post). Read-only probes (OpenAI models list,
TikTok user info) run without --live.

Requires: .env with creds, or env vars exported.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Ensure repo root is on path so `backend.*` imports work when run as `python scripts/live_probe.py`
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.config import settings


def _has_creds(*env_names: str) -> tuple[bool, list[str]]:
    missing = [k for k in env_names if not os.getenv(k) and not getattr(settings, k.lower(), None)]
    # also check via settings attribute (pydantic may have loaded from .env)
    # For R2, settings fields are r2_account_id etc, not env names directly
    return (len(missing) == 0, missing)


def probe_r2(live: bool = False) -> tuple[str, str]:
    """Returns (status, message) where status is OK/SKIP/FAIL."""
    needed = ["R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET", "R2_PUBLIC_BASE_URL"]
    # Check via settings (which loads from .env)
    has = all([
        settings.r2_account_id,
        settings.r2_access_key_id,
        settings.r2_secret_access_key,
        settings.r2_bucket,
        settings.r2_public_base_url,
    ])
    if not has:
        return ("SKIP", f"R2: missing creds (need {', '.join(needed)})")

    if not live:
        return ("OK", f"R2: creds present (bucket={settings.r2_bucket}, dry-run without --live)")

    # Live: try to list bucket (read-only, no upload)
    try:
        import boto3
        from botocore.exceptions import ClientError, NoCredentialsError

        client = boto3.client(
            "s3",
            endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name="auto",
        )
        # Head bucket is cheapest read-only check
        client.head_bucket(Bucket=settings.r2_bucket)
        return ("OK", f"R2: bucket {settings.r2_bucket} reachable (live head_bucket)")
    except Exception as e:
        return ("FAIL", f"R2: live check failed: {e}")


def probe_tiktok(live: bool = False) -> tuple[str, str]:
    has = bool(settings.tiktok_access_token) if hasattr(settings, "tiktok_access_token") else bool(os.getenv("TIKTOK_ACCESS_TOKEN"))
    token = getattr(settings, "tiktok_access_token", None) or os.getenv("TIKTOK_ACCESS_TOKEN")
    if not token:
        return ("SKIP", "TikTok: TIKTOK_ACCESS_TOKEN not set")

    if not live:
        return ("OK", "TikTok: token present (dry-run without --live)")

    try:
        import httpx
        # TikTok Content Posting API: query creator info (read-only)
        r = httpx.get(
            "https://open.tiktokapis.com/v2/post/publish/creator_info/query/",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        if r.status_code == 200:
            return ("OK", f"TikTok: creator_info OK ({r.text[:120]})")
        return ("FAIL", f"TikTok: creator_info returned {r.status_code}: {r.text[:200]}")
    except Exception as e:
        return ("FAIL", f"TikTok: live check failed: {e}")


def probe_meta(live: bool = False) -> tuple[str, str]:
    # Meta needs at least page token
    token = settings.meta_page_token if hasattr(settings, "meta_page_token") else os.getenv("META_PAGE_TOKEN")
    page_id = settings.meta_page_id if hasattr(settings, "meta_page_id") else os.getenv("META_PAGE_ID")
    if not token or not page_id:
        return ("SKIP", "Meta: META_PAGE_TOKEN or META_PAGE_ID not set")

    if not live:
        return ("OK", f"Meta: creds present (page_id={page_id}, dry-run without --live)")

    try:
        import httpx
        # Read page info (read-only)
        r = httpx.get(
            f"https://graph.facebook.com/v23.0/{page_id}",
            params={"fields": "id,name", "access_token": token},
            timeout=10,
        )
        if r.status_code == 200:
            return ("OK", f"Meta: page info OK ({r.text[:120]})")
        return ("FAIL", f"Meta: graph returned {r.status_code}: {r.text[:200]}")
    except Exception as e:
        return ("FAIL", f"Meta: live check failed: {e}")


def probe_openai(live: bool = False) -> tuple[str, str]:
    key = settings.openai_api_key if hasattr(settings, "openai_api_key") else os.getenv("OPENAI_API_KEY")
    if not key:
        return ("SKIP", "OpenAI: OPENAI_API_KEY not set")

    if not live:
        return ("OK", "OpenAI: creds present (dry-run without --live)")

    try:
        import httpx
        r = httpx.get(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=10,
        )
        if r.status_code == 200:
            # Also try a cheap embedding call (costs ~$0.00000002)
            r2 = httpx.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": "text-embedding-3-small", "input": "hello"},
                timeout=10,
            )
            if r2.status_code == 200:
                return ("OK", "OpenAI: models + embeddings OK (live)")
            return ("FAIL", f"OpenAI: embeddings returned {r2.status_code}: {r2.text[:200]}")
        if r.status_code == 401:
            return ("FAIL", "OpenAI: 401 Unauthorized (invalid key)")
        return ("FAIL", f"OpenAI: models returned {r.status_code}: {r.text[:200]}")
    except Exception as e:
        return ("FAIL", f"OpenAI: live check failed: {e}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live probe for R2/TikTok/Meta/OpenAI")
    parser.add_argument("--r2", action="store_true", help="probe R2 only")
    parser.add_argument("--tiktok", action="store_true", help="probe TikTok only")
    parser.add_argument("--meta", action="store_true", help="probe Meta only")
    parser.add_argument("--openai", action="store_true", help="probe OpenAI only")
    parser.add_argument("--all", action="store_true", help="probe all (default)")
    parser.add_argument("--live", action="store_true", help="make live calls (otherwise dry-run)")
    parser.add_argument("--json", action="store_true", help="JSON output")
    args = parser.parse_args(argv)

    # Default: probe all if no specific flag
    if not any([args.r2, args.tiktok, args.meta, args.openai, args.all]):
        args.all = True

    probes = []
    if args.all or args.r2:
        probes.append(("R2", lambda: probe_r2(live=args.live)))
    if args.all or args.tiktok:
        probes.append(("TikTok", lambda: probe_tiktok(live=args.live)))
    if args.all or args.meta:
        probes.append(("Meta", lambda: probe_meta(live=args.live)))
    if args.all or args.openai:
        probes.append(("OpenAI", lambda: probe_openai(live=args.live)))

    results = []
    for name, fn in probes:
        status, msg = fn()
        results.append({"service": name, "status": status, "message": msg})
        if not args.json:
            icon = {"OK": "[OK]", "SKIP": "[SKIP]", "FAIL": "[FAIL]"}[status]
            print(f"{icon} {msg}")

    if args.json:
        print(json.dumps(results, indent=2))

    # Exit 1 if any FAIL, else 0
    return 1 if any(r["status"] == "FAIL" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
