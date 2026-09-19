"""Set DATABASE_URL to a throwaway sqlite file BEFORE any backend import."""
import os
import sys
import tempfile

_TEST_DIR = tempfile.mkdtemp(prefix="autopost_test_")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DIR}/test.db"
if not os.environ.get("ENV"):
    os.environ["ENV"] = "development"
# ensure open-mode auth in tests unless a test overrides it
os.environ.pop("JWT_SECRET", None)
# Never let a developer's local Redis variables turn an ASGI unit test into a
# network call. Redis has its own explicit integration lane.
os.environ["RATE_LIMIT_STORAGE_URI"] = "memory://"


import pytest


@pytest.fixture(autouse=True)
def reset_global_settings_between_tests():
    """Keep legacy direct settings assignments from leaking across test files."""
    from backend.app import config as cfg

    def reset_in_memory_rate_limiter() -> None:
        module = sys.modules.get("backend.app.rate_limit")
        limiter = getattr(module, "limiter", None)
        storage = getattr(getattr(limiter, "_limiter", None), "storage", None)
        if storage is not None and storage.__class__.__module__.endswith(".memory"):
            storage.reset()

    base = {
        "env": "development",
        "jwt_secret": "",
        "database_url": os.environ["DATABASE_URL"],
    }
    cfg.reset_settings(**base)
    reset_in_memory_rate_limiter()
    yield
    cfg.reset_settings(**base)
    reset_in_memory_rate_limiter()
