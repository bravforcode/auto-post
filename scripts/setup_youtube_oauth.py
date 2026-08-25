"""One-time YouTube OAuth consent -> refresh token for .env

Prereq (Google Cloud Console, project where YouTube Data API v3 is ENABLED):
  1. APIs & Services -> Enable "YouTube Data API v3"
  2. OAuth consent screen -> External -> add yourself as Test user
  3. Credentials -> Create OAuth client ID -> Desktop app
     (or Web app with redirect URI http://localhost:8765)

Run:
    .\venv\Scripts\python.exe scripts\setup_youtube_oauth.py --client-id XXX --client-secret YYY
Browser opens -> consent -> this script prints the three .env lines.
"""
from __future__ import annotations

import argparse
import httpx
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--client-id", required=True)
    ap.add_argument("--client-secret", required=True)
    args = ap.parse_args()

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
        raise SystemExit(f"token exchange failed ({r.status_code}): {r.text[:300]}")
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


if __name__ == "__main__":
    main()
