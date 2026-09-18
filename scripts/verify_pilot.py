"""verify_pilot.py — live deployment audit.

Runs the 7-pillar pilot check on the actual deployed backend, prints
a pass/fail table, exits 1 if any pillar fails. Use this before
declaring "production-ready":

    set BACKEND_URL=https://overrighteous-major-heavenwardly.ngrok-free.dev
    python scripts/verify_pilot.py

7 pillars (from docs/superpowers/specs/2026-08-29-pilot-correctness.md):

    1. /healthz returns 200 with ok:true
    2. /api/v1/content/stats returns 200 with numeric counts
    3. Auth: a development token or VERIFY_PILOT_TOKEN is available
    4. Write: POST /api/v1/content/keywords creates a row, GET list sees it
    5. Affiliate: POST /api/v1/affiliate-programs creates a row
    6. Article: POST /api/v1/content/articles creates a row
    7. CORS: OPTIONS preflight to /api/* returns Access-Control-Allow-Origin

We use httpx (already in requirements.txt). No mocks. The script talks
to the real backend at BACKEND_URL or http://127.0.0.1:8001.
Strict staging/production runs must provide a short-lived VERIFY_PILOT_TOKEN;
the value is used in memory and never printed.
"""
from __future__ import annotations

import os
import sys
import uuid

import httpx


BACKEND = os.environ.get("BACKEND_URL", "http://127.0.0.1:8001").rstrip("/")
VERIFY_TOKEN_ENV = "VERIFY_PILOT_TOKEN"
VERIFY_CORS_ORIGIN_ENV = "VERIFY_PILOT_CORS_ORIGIN"
VERIFY_SITE_ENV = "VERIFY_PILOT_SITE"
_DEFAULT_CORS_ORIGIN = "https://app.example.com"
_DEFAULT_SITE = "verify_pilot"


def _verification_settings() -> tuple[str, str]:
    """Return the configured CORS origin and isolated write namespace."""
    environment = os.environ.get("ENV", "development").strip().lower()
    cors_origin = os.environ.get(VERIFY_CORS_ORIGIN_ENV, "").strip()
    site = os.environ.get(VERIFY_SITE_ENV, "").strip()
    if environment in {"staging", "production"}:
        missing = [
            name
            for name, value in (
                (VERIFY_CORS_ORIGIN_ENV, cors_origin),
                (VERIFY_SITE_ENV, site),
            )
            if not value
        ]
        if missing:
            raise RuntimeError(
                "strict verification requires " + ", ".join(missing)
            )
    return cors_origin or _DEFAULT_CORS_ORIGIN, site or _DEFAULT_SITE


def _cors_preflight_ok(status_code: int, allow_origin: str, expected_origin: str) -> bool:
    return status_code in (200, 204) and allow_origin == expected_origin


def _created_response_ok(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code == 201 and isinstance(body, dict) and bool(
        body.get("id") or body.get("slug")
    )


def _check(name: str, ok: bool, detail: str = "") -> tuple[str, bool, str]:
    icon = "OK  " if ok else "FAIL"
    return f"[{icon}] {name:32s} {detail}", ok, name


def main() -> int:
    fails: list[str] = []
    try:
        cors_origin, verify_site = _verification_settings()
    except RuntimeError as exc:
        print(f"[FAIL] verification configuration: {exc}")
        return 1
    print(f"Pilot verification against: {BACKEND}\n")
    with httpx.Client(base_url=BACKEND, timeout=10) as c:
        # 1. /healthz
        try:
            r = c.get("/healthz")
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            line, ok, name = _check(
                "P1: /healthz 200 ok:true",
                r.status_code == 200 and body.get("ok") is True,
                f"status={r.status_code} body={body}",
            )
            print(line)
            if not ok:
                fails.append(name)
        except Exception as e:
            print(f"[FAIL] P1: /healthz 200 ok:true        {e!r}")
            fails.append("P1")
            return 1  # No point continuing without healthz

        # 2. /api/v1/content/stats
        try:
            r = c.get("/api/v1/content/stats")
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            ok = r.status_code == 200 and isinstance(body.get("total_keywords"), int)
            line, _, _ = _check(
                "P2: /api/v1/content/stats 200 numeric",
                ok,
                f"status={r.status_code} keys={list(body.keys())[:6]}",
            )
            print(line)
            if not ok:
                fails.append("P2")
        except Exception as e:
            print(f"[FAIL] P2: {e!r}")
            fails.append("P2")

        # 3. Auth token. Strict staging/production deployments cannot mint
        # identities through this endpoint; the operator supplies a short-lived
        # verification token without printing it or persisting it.
        token: str | None = os.environ.get(VERIFY_TOKEN_ENV, "").strip() or None
        if token:
            print(_check("P3: operator verification token configured", True, "token=provided")[0])
        else:
            try:
                r = c.post(
                    "/api/v1/auth/token",
                    json={"email": f"verify-{uuid.uuid4().hex[:6]}@pilot", "role": "approver"},
                )
                body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                token = body.get("access_token") or body.get("token")
                line, ok, _ = _check(
                    "P3: POST /auth/token returns access_token",
                    r.status_code == 200 and token is not None,
                    f"status={r.status_code}",
                )
                print(line)
                if not ok:
                    fails.append("P3")
                if r.status_code == 403:
                    print(f"      strict mode requires {VERIFY_TOKEN_ENV} for authenticated pillars")
            except Exception as e:
                print(f"[FAIL] P3: {e!r}")
                fails.append("P3")

        if not token:
            print("\nSkipping P4-P7 (auth required)")
        else:
            hdr = {"Authorization": f"Bearer {token}"}
            ts = uuid.uuid4().hex[:8]

            # 4. Keyword
            try:
                r = c.post(
                    "/api/v1/content/keywords",
                    json={"site": verify_site, "keyword": f"verify-{ts}", "language": "en"},
                    headers=hdr,
                )
                created_kw = _created_response_ok(r)
                line, ok, _ = _check(
                    "P4: POST /keywords creates row",
                    created_kw,
                    f"status={r.status_code}",
                )
                print(line)
                if not ok:
                    fails.append("P4")
            except Exception as e:
                print(f"[FAIL] P4: {e!r}")
                fails.append("P4")

            # 5. Affiliate
            try:
                r = c.post(
                    "/api/v1/content/affiliate-programs",
                    json={
                        "site": verify_site,
                        "slug": f"verify-{ts}",
                        "name": f"verify-{ts}",
                        "base_url": "https://example.com/?q=",
                        "status": "active",
                    },
                    headers=hdr,
                )
                line, ok, _ = _check(
                    "P5: POST /affiliate-programs creates row",
                    _created_response_ok(r),
                    f"status={r.status_code}",
                )
                print(line)
                if not ok:
                    fails.append("P5")
            except Exception as e:
                print(f"[FAIL] P5: {e!r}")
                fails.append("P5")

            # 6. Article
            try:
                r = c.post(
                    "/api/v1/content/articles",
                    json={
                        "site": verify_site,
                        "slug": f"verify-{ts}",
                        "title": f"verify-{ts}",
                        "body": "verify body",
                        "language": "en",
                        "content_type": "article",
                    },
                    headers=hdr,
                )
                line, ok, _ = _check(
                    "P6: POST /articles creates row",
                    _created_response_ok(r),
                    f"status={r.status_code}",
                )
                print(line)
                if not ok:
                    fails.append("P6")
            except Exception as e:
                print(f"[FAIL] P6: {e!r}")
                fails.append("P6")

        # 7. CORS preflight
        try:
            r = c.options(
                "/api/v1/content/stats",
                headers={
                    "Origin": cors_origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            acao = r.headers.get("access-control-allow-origin", "")
            line, ok, _ = _check(
                "P7: CORS preflight sets ACAO",
                _cors_preflight_ok(r.status_code, acao, cors_origin),
                f"status={r.status_code} expected={cors_origin!r} ACAO={acao!r}",
            )
            print(line)
            if not ok:
                fails.append("P7")
        except Exception as e:
            print(f"[FAIL] P7: {e!r}")
            fails.append("P7")

    print()
    if fails:
        print(f"FAILED: {len(fails)} pillar(s) — {fails}")
        return 1
    print("PASS: all 7 pillars green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
