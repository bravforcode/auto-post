r"""One-time YouTube OAuth consent -> refresh token for .env  (with live preflight)

Prereq (Google Cloud Console — SAME project where YouTube Data API v3 is ENABLED):
  1. APIs & Services -> Enable "YouTube Data API v3"
  2. OAuth consent screen -> External -> add yourself as Test user
  3. Credentials -> Create credentials -> OAuth client ID (Desktop app or
     Web app with redirect URI http://localhost:8765)

Run:
    .\venv\Scripts\python.exe scripts\setup_youtube_oauth.py --client-id XXX.apps.googleusercontent.com --client-secret YYY

The script validates the client_id AGAINST GOOGLE before opening the browser,
so you never see "Error 401: invalid_client" cold. Then prints .env lines.
"""
from __future__ import annotations

import argparse
import httpx
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from _yt_common import (
    SA_REJECTION,
    classify_google_json,
    client_id_looks_valid,
    consent_page_rejects_client,
)

REDIRECT = "http://localhost:8765"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"

_captured: dict[str, str] = {}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        _captured["code"] = (q.get("code") or [""])[0]
        _captured["error"] = (q.get("error") or [""])[0]
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"<h1>OK - return to terminal</h1>")

    def log_message(self, *a):  # silence
        pass


def preflight(client_id: str) -> None:
    """Ask Google whether it knows this client BEFORE opening any browser."""
    if not client_id_looks_valid(client_id):
        raise SystemExit(
            f"[preflight] {client_id[:30]}... is NOT an OAuth client ID "
            "(must end with .apps.googleusercontent.com). You likely pasted an API key. "
            "Fix: Console -> APIs & Services -> Credentials -> Create credentials -> OAuth client ID."
        )
    q = urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": REDIRECT,
        "response_type": "code", "scope": SCOPE, "access_type": "offline",
    })
    r = httpx.get(f"{AUTH_URL}?{q}", timeout=20)
    if consent_page_rejects_client(r.text):
        raise SystemExit(
            "[preflight] Google does NOT recognise this client_id (Error 401 invalid_client).\n"
            "  Common causes:\n"
            "   a) typo / wrong value pasted\n"
            "   b) OAuth client created in a DIFFERENT project than the one with YouTube Data API enabled\n"
            "  Fix: open https://console.cloud.google.com/apis/credentials — pick the project where you\n"
            "  enabled YouTube Data API v3 — create/reuse an OAuth client ID there.\n"
            "  Or run scripts/youtube_doctor.py for layer-by-layer diagnosis."
        )
    print("[preflight] client_id recognised by Google ✓")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--client-id", default="")
    ap.add_argument("--client-secret", default="")
    ap.add_argument("--client-json", default="", help="downloaded OAuth client_secret_*.json (preferred)")
    args = ap.parse_args()

    if args.client_json:
        kind, data = classify_google_json(args.client_json)
        if kind == "service_account":
            raise SystemExit("[preflight] " + SA_REJECTION.format(email=data.get("client_email", "?")))
        if kind != "oauth_client" or not data.get("client_id"):
            raise SystemExit(
                "[preflight] not an OAuth client JSON. Expected the file downloaded from "
                "Console -> Credentials -> your OAuth client (download icon). "
                f"Got keys: {list(data)[:5]}"
            )
        args.client_id = data["client_id"]
        args.client_secret = data["client_secret"]
        print(f"[preflight] loaded OAuth client from JSON ({args.client_id[:28]}...)")

    preflight(args.client_id)

    srv = HTTPServer(("localhost", 8765), _Handler)
    url = AUTH_URL + "?" + urllib.parse.urlencode(
        {
            "client_id": args.client_id,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    print("Opening browser for consent...\n" + url)
    webbrowser.open(url)
    srv.handle_request()  # wait for single redirect

    if _captured.get("error") or not _captured.get("code"):
        raise SystemExit(f"consent failed: {_captured}")

    r = httpx.post(
        TOKEN_URL,
        data={
            "client_id": args.client_id,
            "client_secret": args.client_secret,
            "code": _captured["code"],
            "grant_type": "authorization_code",
            "redirect_uri": REDIRECT,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=30,
    )
    if r.status_code != 200:
        msg = r.json().get("error_description", r.text[:200]) if r.headers.get("content-type", "").startswith("application/json") else r.text[:200]
        raise SystemExit(f"token exchange failed ({r.status_code}): {msg}")
    tok = r.json()
    if "refresh_token" not in tok:
        raise SystemExit(
            "no refresh_token returned — revoke the app at "
            "https://myaccount.google.com/permissions and rerun (needs prompt=consent)"
        )
    print("\n# add these lines to C:\\auto-post\\.env")
    print(f"YOUTUBE_CLIENT_ID={args.client_id}")
    print(f"YOUTUBE_CLIENT_SECRET={args.client_secret}")
    print(f"YOUTUBE_REFRESH_TOKEN={tok['refresh_token']}")
    print("\nthen verify everything end-to-end:")
    print("  .\\venv\\Scripts\\python.exe scripts\\youtube_doctor.py")


if __name__ == "__main__":
    main()
