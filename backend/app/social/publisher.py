"""Abstract publisher interface. All platform publishers implement this."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

@dataclass
class ContentPayload:
    """What the orchestrator hands to a publisher."""
    text: str
    hashtags: list[str]
    media_path: str | None  # local file path or URL
    media_type: str  # "image" | "video" | "none"
    cta_url: str | None
    language: str = "th"
    # Optional platform hints
    title: str | None = None  # for YouTube, blog
    description: str | None = None
    tags: list[str] | None = None
    scheduled_at: str | None = None  # ISO 8601
    content_hash: str = ""  # for dedup


@dataclass
class PublishResult:
    success: bool
    post_id: str | None
    platform: str
    url: str | None
    error: str | None
    retries: int = 0
    rate_limited_until: str | None = None  # ISO 8601


@runtime_checkable
class Publisher(Protocol):
    """Every platform publisher implements this. No inheritance required."""
    name: str

    def auth_check(self) -> bool:
        """Return True if credentials are present and token is valid."""
        ...

    def post(self, content: ContentPayload, *, live: bool = False) -> PublishResult:
        """Publish content. live=False = dry run (don't actually call API)."""
        ...

    def delete(self, post_id: str) -> bool:
        """Delete a previously published post."""
        ...

    def get_metrics(self, post_id: str) -> dict:
        """Return {views, likes, comments, shares} or empty dict if unavailable."""
        ...
