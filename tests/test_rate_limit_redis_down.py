"""Tests for backend/app/rate_limit.py startup detection.

Per pilot spec section 4, two tests pin the rate-limiter's
degraded-mode behaviors at startup:

  1. test_redis_down_at_startup_logs_loud
     - When _resolve_storage_uri() falls through to memory://
     because no usable Redis is configured, the script must log a
     loud warning (not silent) so an operator notices the cap
     is per-process only.

  2. test_multi_worker_with_memory_storage_warns
     - When memory:// is in use (per-process), and the operator
     has multiple uvicorn workers (--workers N > 1), the rate
     limit is per-process and can be bypassed by round-robin
     requests. The script must warn loudly so the operator
     switches to redis:// storage.

The current code's _resolve_storage_uri() picks the best
storage URI but doesn't log anything about its decision. Tests
pin the "loud on degraded" contract.
"""
import logging
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


def test_redis_down_at_startup_logs_loud(monkeypatch, caplog):
    """When no Redis is configured, the rate-limiter must log a
    loud warning that an operator will see. Today: silent.
    """
    # Strip all redis env so _resolve_storage_uri falls through to
    # memory://
    for k in ("RATE_LIMIT_STORAGE_URI", "REDIS_URL", "CELERY_BROKER_URL"):
        monkeypatch.delenv(k, raising=False)
    # Force settings.redis_url to empty too
    from backend.app import config as cfg
    from backend.app.config import Settings
    cfg.settings = Settings(_env_file=None, redis_url="")

    # Reimport to pick up the env state
    import importlib
    from backend.app import rate_limit
    importlib.reload(rate_limit)

    with caplog.at_level(logging.WARNING):
        uri = rate_limit._resolve_storage_uri()
    assert uri == "memory://", f"expected memory:// fallback, got {uri!r}"
    # The warning must be visible in the log (operator grep target).
    log_text = " ".join(rec.message for rec in caplog.records)
    assert (
        "memory" in log_text.lower()
        or "per-process" in log_text.lower()
        or "redis" in log_text.lower()
    ), f"no warning logged about memory:// fallback; got: {log_text!r}"


def test_multi_worker_with_memory_storage_warns(monkeypatch, caplog):
    """When memory:// storage is in use and the operator has
    multiple workers, the rate limit is per-process and an
    attacker can round-robin. The script must warn.

    Pin: when memory:// is selected and the env var
    UVICORN_WORKERS (or --workers) indicates >1, a warning
    must be logged.

    Today: silent. This test is RED.
    """
    for k in ("RATE_LIMIT_STORAGE_URI", "REDIS_URL", "CELERY_BROKER_URL"):
        monkeypatch.delenv(k, raising=False)
    from backend.app import config as cfg
    from backend.app.config import Settings
    cfg.settings = Settings(_env_file=None, redis_url="")
    # Simulate multi-worker
    monkeypatch.setenv("UVICORN_WORKERS", "4")

    import importlib
    from backend.app import rate_limit
    importlib.reload(rate_limit)

    with caplog.at_level(logging.WARNING):
        uri = rate_limit._resolve_storage_uri()
    assert uri == "memory://"
    log_text = " ".join(rec.message for rec in caplog.records)
    assert (
        "multi" in log_text.lower()
        or "worker" in log_text.lower()
        or "per-process" in log_text.lower()
    ), f"no multi-worker warning logged; got: {log_text!r}"


def test_production_without_explicit_redis_refuses_api_boot(monkeypatch):
    """Production must not silently fall back to per-process revocation data."""
    from backend.app import config as cfg
    from backend.main import app

    monkeypatch.delenv("REDIS_URL", raising=False)
    cfg.reset_settings(
        env="production",
        jwt_secret="test-production-jwt-secret-32-bytes-minimum!!",
        tenant_mode="single",
        cors_origins="https://pilot.example.test",
    )

    with pytest.raises(RuntimeError, match="requires an explicit REDIS_URL"):
        with TestClient(app):
            pass


def test_staging_without_explicit_redis_refuses_rate_limit_storage(monkeypatch):
    from backend.app import config as cfg
    from backend.app import rate_limit

    for key in ("RATE_LIMIT_STORAGE_URI", "REDIS_URL", "CELERY_BROKER_URL"):
        monkeypatch.delenv(key, raising=False)
    cfg.reset_settings(env="staging", redis_url="")

    with pytest.raises(RuntimeError, match="ENV=staging requires an explicit Redis"):
        rate_limit._resolve_storage_uri()


def test_rate_limit_ignores_spoofed_client_header_from_untrusted_peer(monkeypatch):
    from backend.app import rate_limit

    monkeypatch.setenv("TRUSTED_PROXY_NETWORKS", "172.30.0.0/24")
    request = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.10"),
        headers={"x-auto-post-client-ip": "198.51.100.20"},
    )

    assert rate_limit._client_address(request) == "203.0.113.10"


def test_rate_limit_uses_caddy_client_header_from_trusted_peer(monkeypatch):
    from backend.app import rate_limit

    monkeypatch.setenv("TRUSTED_PROXY_NETWORKS", "172.30.0.0/24")
    request = SimpleNamespace(
        client=SimpleNamespace(host="172.30.0.5"),
        headers={"x-auto-post-client-ip": "198.51.100.20"},
    )

    assert rate_limit._client_address(request) == "198.51.100.20"
