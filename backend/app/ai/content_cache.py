"""Content-hash-keyed dedup cache. In-memory + optional SQLite persistence.

Why: when the same topic+platform+language combo comes up within 7 days,
reuse the previous output instead of burning another LLM call.
"""
from __future__ import annotations
import hashlib
from datetime import datetime, timedelta

def cache_key(topic: str, platform: str, language: str) -> str:
    """Deterministic sha256 of (topic, platform, language)."""
    raw = f"{topic.strip().lower()}|{platform.strip().lower()}|{language.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

class ContentCache:
    """In-memory cache with TTL. Use a single instance per process."""

    def __init__(self, ttl_days: int = 7):
        self.ttl = timedelta(days=ttl_days)
        self._store: dict[str, dict] = {}  # key -> {"value": ..., "stored_at": ...}

    def get(self, key: str) -> dict | None:
        entry = self._store.get(key)
        if not entry:
            return None
        if datetime.utcnow() - entry["stored_at"] > self.ttl:
            del self._store[key]
            return None
        return entry["value"]

    def set(self, key: str, value: dict) -> None:
        self._store[key] = {"value": value, "stored_at": datetime.utcnow()}

    def clear(self) -> None:
        self._store.clear()
