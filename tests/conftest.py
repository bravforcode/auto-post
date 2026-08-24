"""Set DATABASE_URL to a throwaway sqlite file BEFORE any backend import."""
import os
import tempfile

_TEST_DIR = tempfile.mkdtemp(prefix="autopost_test_")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DIR}/test.db"
os.environ.setdefault("ENV", "development")
# ensure open-mode auth in tests unless a test overrides it
os.environ.pop("JWT_SECRET", None)
