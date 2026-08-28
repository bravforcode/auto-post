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
