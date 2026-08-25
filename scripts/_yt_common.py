"""Shared YouTube setup/diagnostic helpers (imported by wizard, doctor, tests)."""
from __future__ import annotations

import json

AUTH_MARKERS = ("invalid_client", "Error 401")


def client_id_looks_valid(client_id: str) -> bool:
    """OAuth client IDs end with .apps.googleusercontent.com; API keys start with AIza."""
    return bool(client_id) and client_id.endswith(".apps.googleusercontent.com")


def consent_page_rejects_client(html: str) -> bool:
    """Google renders HTTP-200 error pages for unknown clients — scan markers."""
    return any(m in html for m in AUTH_MARKERS)


def classify_google_json(path: str) -> tuple[str, dict]:
    """Identify which kind of Google credential JSON this is.

    Returns (kind, data):
      "oauth_client"    — downloadable client_secret_*.json (USABLE for our flow)
      "service_account" — gen-lang-client-*.json style key (CANNOT upload to YouTube)
      "unknown"
    """
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except Exception:
        return "unknown", {}
    if isinstance(data.get("installed"), dict):
        return "oauth_client", data["installed"]
    if isinstance(data.get("web"), dict):
        return "oauth_client", data["web"]
    if "private_key" in data and "client_email" in data:
        return "service_account", data
    return "unknown", data


SA_REJECTION = (
    "This is a SERVICE ACCOUNT key ({email}). YouTube Data API does NOT allow "
    "service accounts to upload videos — uploads require an end-user OAuth "
    "consent (scope youtube.upload). Delete this key (Console -> IAM & Admin -> "
    "Service Accounts -> Keys) and instead create: APIs & Services -> Credentials "
    "-> Create credentials -> OAuth client ID."
)
