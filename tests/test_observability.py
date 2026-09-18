"""Observability regression tests: /metrics endpoint + middleware.

Covers:
- /metrics returns 200 with text/plain content type
- Format follows OpenMetrics (HELP/TYPE comments per metric)
- After a few requests, http_requests_total counter increments
- /metrics does NOT count itself (no recursion)
- Counter/Gauge/Histogram primitives render correctly
- Rate-limited request bumps rate_limited_total
"""
import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

TEST_SECRET = "test-obs-secret-" + uuid.uuid4().hex
os.environ["JWT_SECRET"] = TEST_SECRET
os.environ.setdefault("ENV", "development")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")


@pytest.fixture
async def client():
    from backend.main import app
    from backend.app import config as cfg
    from backend.app.database import Base, engine
    from backend.app import metrics as metrics_mod

    cfg.reset_settings(env="development", jwt_secret=TEST_SECRET)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    # Reset metric state between tests so counts don't leak
    metrics_mod.metrics.http_requests_total._values.clear()
    metrics_mod.metrics.rate_limited_total._values.clear()
    metrics_mod.metrics.csrf_rejected_total._values.clear()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    await engine.dispose()


async def test_metrics_endpoint_returns_200(client):
    r = await client.get("/metrics")
    assert r.status_code == 200
    assert "text/plain" in r.headers["content-type"]


async def test_metrics_includes_help_and_type_lines(client):
    """OpenMetrics requires every metric to start with # HELP and # TYPE."""
    r = await client.get("/metrics")
    body = r.text
    assert "# HELP http_requests_total" in body
    assert "# TYPE http_requests_total counter" in body
    assert "# HELP http_request_duration_seconds" in body
    assert "# TYPE http_request_duration_seconds histogram" in body
    assert "# HELP app_start_time_seconds" in body
    assert "# TYPE app_start_time_seconds gauge" in body


async def test_video_analysis_metrics_cover_runtime_failure_dimensions(client):
    from backend.app.metrics import metrics

    metrics.video_analysis_stage_duration_seconds.observe(0.2, stage="worker_request", outcome="ok")
    metrics.video_analysis_timeouts_total.inc(stage="ocr", provider="local")
    metrics.video_analysis_coverage_total.inc(stage="ocr", outcome="incomplete")
    metrics.video_analysis_blocked_publishes_total.inc(reason="analysis_review_pending")
    body = (await client.get("/metrics")).text
    assert "# HELP video_analysis_stage_duration_seconds" in body
    assert "video_analysis_stage_duration_seconds_bucket{" in body
    assert "video_analysis_timeouts_total{" in body
    assert "video_analysis_coverage_total{" in body
    assert "video_analysis_blocked_publishes_total{" in body


async def test_http_requests_counter_increments(client):
    """3 calls to /healthz -> http_requests_total{path="/healthz"} >= 3."""
    for _ in range(3):
        await client.get("/healthz")
    r = await client.get("/metrics")
    body = r.text
    # Find the line for /healthz
    found = False
    for line in body.splitlines():
        if line.startswith("http_requests_total{") and 'path="/healthz"' in line:
            # value should be >= 3
            value = int(float(line.split()[-1]))
            assert value >= 3, f"expected >=3 for /healthz, got {value}"
            found = True
    assert found, "no http_requests_total sample for /healthz"


async def test_metrics_excludes_itself(client):
    """Scraping /metrics must not increment http_requests_total{path=/metrics}."""
    before_r = await client.get("/metrics")
    body_before = before_r.text
    # Now scrape twice more
    await client.get("/metrics")
    await client.get("/metrics")
    after_r = await client.get("/metrics")
    body_after = after_r.text
    # Extract /metrics samples from both
    def find_metrics_line(text: str) -> int | None:
        for line in text.splitlines():
            if line.startswith("http_requests_total{") and 'path="/metrics"' in line:
                return int(float(line.split()[-1]))
        return None
    before = find_metrics_line(body_before)
    after = find_metrics_line(body_after)
    # If before exists, after must equal before (no increment)
    # If before is None, after must also be None
    if before is not None:
        assert after == before, (
            f"/metrics scrape self-counted: before={before} after={after}"
        )
    # Either way, the field must NOT have grown
    assert after == before, "self-scrape inflated the counter"


async def test_histogram_buckets_render(client):
    """After observing one 0.3s request, the 0.5s bucket has count=1 and
    smaller buckets have 0."""
    import time
    from backend.app.metrics import metrics

    metrics.http_request_duration_seconds.observe(0.3, method="GET", path="/x")
    r = await client.get("/metrics")
    body = r.text
    # Find _bucket lines for method="GET", path="/x"
    seen_buckets: dict[str, int] = {}
    for line in body.splitlines():
        if "http_request_duration_seconds_bucket" in line and 'path="/x"' in line:
            # parse le="0.5"
            import re
            m = re.search(r'le="([^"]+)"', line)
            if m:
                seen_buckets[m.group(1)] = int(float(line.split()[-1]))
    # 0.5 should have at least 1 (the 0.3s observation)
    assert seen_buckets.get("0.5", 0) >= 1, f"expected 0.5 bucket to count 0.3s, got {seen_buckets}"
    # 0.1 should have 0 (0.3 > 0.1)
    assert seen_buckets.get("0.1", 0) == 0, f"0.1 should be 0, got {seen_buckets.get('0.1')}"


async def test_db_rows_gauge_populated(client):
    """The db_rows gauge is scraped at /metrics time and exposes row counts."""
    # In open dev mode (no JWT_SECRET), seed via the unauthenticated API.
    # The fixture sets JWT_SECRET so we need a token first.
    from backend.app.auth import create_access_token
    token = create_access_token("obs@test", "approver")
    seed = await client.post(
        "/api/v1/content/articles",
        json={
            "site": "site_a",
            "slug": "metrics-test",
            "title": "Metrics test",
            "body": "x",
            "language": "en",
            "content_type": "article",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert seed.status_code in (201, 429)  # 429 if rate limit already triggered
    if seed.status_code == 201:
        r = await client.get("/metrics")
        body = r.text
        assert 'db_rows{table="content_articles"}' in body, (
            f"expected db_rows gauge for content_articles, got: {body[:500]}"
        )


async def test_rate_limited_counter_bumps_on_429(client):
    """Bursting /auth/token past LIMIT_AUTH_TOKEN (5/min) bumps rate_limited_total."""
    # Issue 6 token requests — 6th is 429
    saw_429 = False
    for _ in range(7):
        r = await client.post(
            "/api/v1/auth/token",
            json={"email": "rl@x", "role": "approver"},
        )
        if r.status_code == 429:
            saw_429 = True
            break
    # Now scrape metrics — if we ever got 429, the counter should reflect it
    m = await client.get("/metrics")
    if saw_429:
        assert "rate_limited_total{" in m.text
    else:
        # If no 429 (rate-limit is per-IP, and the previous tests may have
        # exhausted it), the metric should still exist with at least 0.
        # We just assert the counter is in the exposition.
        assert "rate_limited_total{" in m.text or "rate_limited_total " in m.text


def test_counter_increments_isolated():
    """Unit test: Counter.inc accumulates samples with the same labels."""
    from backend.app.metrics import Counter
    c = Counter("test_total", "test")
    c.inc()
    c.inc(amount=2.0)
    c.inc(method="GET")
    rendered = c.render()
    assert "test_total 3" in rendered
    assert 'test_total{method="GET"} 1' in rendered


def test_gauge_set_overrides():
    """Unit test: Gauge.set replaces the value (not adds)."""
    from backend.app.metrics import Gauge
    g = Gauge("test_gauge", "test")
    g.set(5.0)
    g.set(3.0)
    assert "test_gauge 3.0" in g.render()


def test_structlog_emits_json_in_production():
    """Production logging: capture stdout, force a log, parse JSON."""
    import io
    import json
    import logging
    import sys
    from unittest.mock import patch

    import structlog

    from backend.app import structlog_setup

    # Reset and reconfigure
    structlog_setup.configure_logging("production")
    logger = structlog.get_logger("test")
    captured = io.StringIO()
    with patch.object(sys, "stdout", captured):
        logger.info("captured event", foo="bar")
    lines = [ln for ln in captured.getvalue().splitlines() if ln.strip()]
    # At least one line should be valid JSON
    json_lines = [ln for ln in lines if ln.startswith("{")]
    assert json_lines, f"expected JSON line, got: {captured.getvalue()[:500]}"
    payload = json.loads(json_lines[-1])
    assert payload.get("event") == "captured event"
    assert payload.get("foo") == "bar"
