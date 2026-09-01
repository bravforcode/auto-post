"""Plausible Analytics client. No cookie banner required (PDPA-friendly).

Env:
    PLAUSIBLE_URL — e.g. https://plausible.yourdomain.com (self-hosted) or https://plausible.io (paid)
    PLAUSIBLE_DOMAIN — the site domain (e.g. auto-post-th.fly.dev)

If PLAUSIBLE_URL is not set, all calls are silent no-ops.
"""
from __future__ import annotations
import os
import logging
import json
import httpx

logger = logging.getLogger(__name__)


def track_event(*, name: str, url: str, props: dict | None = None) -> None:
    """Send an event to Plausible. No-op if PLAUSIBLE_URL is not configured."""
    base = os.getenv("PLAUSIBLE_URL", "")
    domain = os.getenv("PLAUSIBLE_DOMAIN", "")
    if not base or not domain:
        return  # no-op
    payload = {
        "name": name,
        "url": url,
        "domain": domain,
    }
    if props:
        payload["props"] = json.dumps(props)
    try:
        httpx.post(f"{base.rstrip('/')}/api/event", data=payload, timeout=5)
    except Exception as exc:
        logger.debug("plausible_event_failed name=%s err=%s", name, exc)
