"""Shared YouTube setup/diagnostic helpers (imported by wizard, doctor, tests)."""
from __future__ import annotations

AUTH_MARKERS = ("invalid_client", "Error 401")


def client_id_looks_valid(client_id: str) -> bool:
    """OAuth client IDs end with .apps.googleusercontent.com; API keys start with AIza."""
    return bool(client_id) and client_id.endswith(".apps.googleusercontent.com")


def consent_page_rejects_client(html: str) -> bool:
    """Google renders HTTP-200 error pages for unknown clients — scan markers."""
    return any(m in html for m in AUTH_MARKERS)
