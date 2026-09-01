"""Cross-platform content hash for dedup. Same content published to
different platforms is OK; same content published to the SAME platform
twice in 24h is not.
"""
from __future__ import annotations
import hashlib
import time
from backend.app.social.publisher import ContentPayload

# Fields that are content (vs. metadata) — only these contribute to hash
CONTENT_FIELDS = ("text", "hashtags", "media_path", "cta_url", "title", "description", "language")


def content_hash(payload: ContentPayload) -> str:
    """Deterministic sha256 of the content fields."""
    parts = []
    for f in CONTENT_FIELDS:
        v = getattr(payload, f, None)
        if v is None:
            parts.append(f"{f}=∅")
        elif isinstance(v, list):
            parts.append(f"{f}=" + "|".join(sorted(str(x) for x in v)))
        else:
            parts.append(f"{f}={v}")
    raw = "\n".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class HashStore:
    """In-memory dedup store. Per-process; production would back to Redis."""

    def __init__(self, cooldown_hours: int = 24):
        self.cooldown_sec = cooldown_hours * 3600
        # key: (hash, platform) -> {"recorded_at": epoch, "post_id": "..."}
        self._store: dict[tuple[str, str], dict] = {}

    def seen_recently(self, h: str, platform: str) -> bool:
        entry = self._store.get((h, platform))
        if not entry:
            return False
        return (time.time() - entry["recorded_at"]) < self.cooldown_sec

    def record(self, h: str, platform: str, post_id: str) -> None:
        self._store[(h, platform)] = {"recorded_at": time.time(), "post_id": post_id}

    def clear(self) -> None:
        self._store.clear()
