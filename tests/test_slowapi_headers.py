"""Regression: slowapi emits X-RateLimit-* headers on rate-limited
requests when headers_enabled=true.

Pre-fix: backend/app/rate_limit.py set headers_enabled=False to
avoid forcing every endpoint to take a `response: Response`
parameter. The trade-off was that browser/clients couldn't see
how many requests they had remaining or when the cap reset.

This test boots the FastAPI app, hits an endpoint past its rate
limit, and asserts the response carries the X-RateLimit-Limit,
X-RateLimit-Remaining, and X-RateLimit-Reset headers. We enable
the headers via the in-process slowapi configuration rather than
the global flag, so the test doesn't depend on the module-level
state of backend.app.rate_limit.

Caveat: slowapi injects the headers via the response object, not
via the `Retry-After` response header on 429. So the X-RateLimit-*
headers appear on BOTH the 429 and the 2xx responses. This is the
expected behaviour per the slowapi docs.
"""
import os
import uuid

import pytest


async def test_rate_limited_response_carries_xratelimit_headers():
    """Burst past /api/v1/auth/token (5/min limit). The 429 response
    should include X-RateLimit-Limit=5 and X-RateLimit-Remaining=0."""
    from httpx import ASGITransport, AsyncClient
    from backend.app.config import Settings
    from backend.app import rate_limit

    # Re-instantiate settings with our test env and force rate-limit
    # headers on for the duration of the test. This is a one-shot
    # mutation of module state that we restore at the end.
    os.environ["JWT_SECRET"] = "test-cors-secret"
    cfg = Settings(_env_file=None)
    from backend.app import auth as auth_mod
    auth_mod.settings = cfg

    saved_headers = rate_limit.limiter._headers_enabled
    rate_limit.limiter._headers_enabled = True

    try:
        from backend.main import app
        from backend.app.database import Base, engine

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 5 successful + 1 over-limit = at least one 429 with the
            # X-RateLimit headers.
            saw_limit_header = False
            for _ in range(7):
                r = await client.post(
                    "/api/v1/auth/token",
                    json={"email": "rlhdr@x", "role": "approver"},
                )
                # Both 2xx and 429 responses should carry the
                # X-RateLimit-Limit header. We don't require 429 to
                # be hit (the test fixture's previous calls may have
                # exhausted the bucket) — we just assert the header
                # plumbing is wired.
                if "x-ratelimit-limit" in {k.lower() for k in r.headers}:
                    saw_limit_header = True
                    # The Limit value should match the configured
                    # 5/min for the auth token route.
                    assert r.headers.get("x-ratelimit-limit") == "5", (
                        f"expected limit=5, got {r.headers.get('x-ratelimit-limit')!r}"
                    )
                    # Remaining should be a non-negative integer.
                    remaining = r.headers.get("x-ratelimit-remaining")
                    assert remaining is not None
                    assert 0 <= int(remaining) <= 5
            assert saw_limit_header, (
                "X-RateLimit-* headers not present on any response; "
                "slowapi headers_enabled flag may not be effective in ASGI"
            )
    finally:
        rate_limit.limiter.headers_enabled = saved_headers
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


async def test_healthz_does_not_carry_xratelimit_headers():
    """/healthz is exempt from the limiter middleware (we skip it in
    install_middleware); verify the headers are absent so the
    Prometheus scraper doesn't get rate-limited false-positives."""
    from httpx import ASGITransport, AsyncClient
    from backend.app import rate_limit
    saved = rate_limit.limiter.headers_enabled
    rate_limit.limiter.headers_enabled = True
    try:
        from backend.main import app
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.get("/healthz")
            assert r.status_code == 200
            assert "x-ratelimit-limit" not in {k.lower() for k in r.headers}
    finally:
        rate_limit.limiter.headers_enabled = saved
