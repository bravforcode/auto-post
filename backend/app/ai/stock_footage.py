"""Pexels stock footage fetcher — 200 req/hr free tier.

Fetches video clips matching search keywords. No API key required for
basic JSON API search results, but we use the official API for
reliability. Free tier: 200 req/hr, 20,000 req/month.

Get free API key: https://www.pexels.com/api/

Env:
    PEXELS_API_KEY — required for live fetches. Empty = no-op (returns None).

Usage:
    from backend.app.ai.stock_footage import fetch_clip
    path = fetch_clip("coding laptop", out_dir="/tmp/clips")
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
PEXELS_API_URL = "https://api.pexels.com/videos/search"


def fetch_clip(
    query: str,
    out_dir: str | Path,
    *,
    min_duration_sec: int = 10,
    orientation: str = "portrait",  # "portrait" for vertical video
    max_results: int = 5,
) -> Path | None:
    """Fetch first matching video clip and save to out_dir.

    Returns the local file path, or None if no clip / no key / error.
    """
    if not PEXELS_API_KEY:
        logger.debug("PEXELS_API_KEY not set; cannot fetch clips")
        return None

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    params = {
        "query": query,
        "per_page": max_results,
        "orientation": orientation,
        "min_duration": min_duration_sec,
    }
    url = f"{PEXELS_API_URL}?{urllib.parse.urlencode(params)}"

    try:
        req = urllib.request.Request(
            url,
            headers={"Authorization": PEXELS_API_KEY},
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode())
    except Exception as exc:
        logger.warning("pexels search failed for '%s': %s", query, exc)
        return None

    videos = data.get("videos", [])
    if not videos:
        logger.info("pexels: no videos for '%s'", query)
        return None

    # Pick the shortest matching video (saves bandwidth, fits in Shorts)
    video = min(
        videos,
        key=lambda v: v.get("duration", 999),
    )

    # Choose the lowest-res vertical file that still meets min duration
    files = [
        f for f in video.get("video_files", [])
        if f.get("width", 0) <= 720 and f.get("height", 0) >= 720  # vertical
    ]
    if not files:
        # Fallback: any file
        files = video.get("video_files", [])
    if not files:
        return None

    file_url = files[0].get("link")
    if not file_url:
        return None

    # Download
    safe_query = "".join(c if c.isalnum() else "_" for c in query)[:40]
    target = out_path / f"pexels_{safe_query}_{video.get('id', 0)}.mp4"

    try:
        with urllib.request.urlopen(file_url, timeout=60) as r:
            with open(target, "wb") as f:
                shutil.copyfileobj(r, f)
        logger.info("pexels: saved %s (%d bytes)", target, target.stat().st_size)
        return target
    except Exception as exc:
        logger.warning("pexels download failed: %s", exc)
        return None
