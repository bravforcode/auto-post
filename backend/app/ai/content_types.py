"""Content type definitions for the AI Content Engine (Task 1).

These dataclasses are the canonical shape of content flowing through the
pipeline. Every other module in this plan imports from here:
  - Script     → TikTok, YouTube Shorts, IG Reels
  - BlogPost   → long-form blog
  - SocialCaption → FB / IG / Threads / X / LinkedIn
  - VideoScene → one segment of a composed video
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field


@dataclass
class Script:
    """Short-form video script. Thai or English.

    Used for TikTok, YouTube Shorts, IG Reels. ``target_duration_sec`` is
    honored by the video assembler when cutting clips.
    """

    hook: str
    body: list[str]
    cta: str
    title: str
    description: str
    hashtags: list[str]
    language: str  # "th" or "en"
    target_duration_sec: int = 30

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, s: str) -> "Script":
        d = json.loads(s)
        return cls(**d)


@dataclass
class BlogPost:
    """Long-form blog content. Thai or English."""

    title: str
    body: str  # markdown
    meta_description: str  # <= 160 chars for SEO
    slug: str
    target_keyword: str
    secondary_keywords: list[str] = field(default_factory=list)
    language: str = "th"
    word_count: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SocialCaption:
    """Single post for FB/IG/Threads/X/LinkedIn. Includes text + media URLs."""

    text: str  # caption body
    hashtags: list[str]
    media_url: str | None  # optional image/video URL
    cta_url: str | None  # optional link
    language: str = "th"
    platform: str = "facebook"  # facebook | instagram | threads | x | linkedin

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class VideoScene:
    """One segment of a video — visual query + on-screen text overlay.

    Used by video_client to fetch stock footage and compose with text.
    ``duration_sec`` determines how long the clip holds.
    """

    visual_query: str  # Pexels search term
    text_overlay: str | None = None  # Thai/English text to overlay (Pillow)
    duration_sec: int = 5
    voiceover_text: str | None = None  # TTS line

    def to_dict(self) -> dict:
        return asdict(self)