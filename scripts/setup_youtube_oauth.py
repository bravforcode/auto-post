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
import os
import shutil
import subprocess
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import sys as _sys, os as _os
_SCRIPT_DIR = _os.path.dirname(_os.path.abspath(__file__))
_PROJECT_ROOT = _os.path.dirname(_SCRIPT_DIR)
# Directly running a script gives Python only scripts/ on sys.path. Include
# the repository root so the optional Settings fallback works on WSL as well
# as when launched from the Windows venv.
_sys.path.insert(0, _PROJECT_ROOT)
_sys.path.insert(0, _SCRIPT_DIR)
from _yt_common import (
    SA_REJECTION,
    classify_google_json,
    client_id_looks_valid,
    consent_page_rejects_client,
)

REDIRECT = "http://localhost:8765"
SCOPE = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/userinfo.email"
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
    print("[preflight] client_id recognised by Google [OK]")


def _launch_windows_browser(powershell: str, url: str) -> None:
    """Spawn Windows' default browser without coupling tests to subprocess."""
    subprocess.Popen(
        [powershell, "-NoProfile", "-Command", f"Start-Process '{url}'"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _open_consent_browser(url: str) -> None:
    """Open the operator's default browser, including from WSL."""
    powershell = shutil.which("powershell.exe")
    if os.environ.get("WSL_DISTRO_NAME") and powershell:
        # The URL contains no client secret. Opening Windows' default browser
        # preserves the operator's existing Google session instead of using a
        # fresh headless Chromium profile inside WSL.
        _launch_windows_browser(powershell, url)
        return
    webbrowser.open(url)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--client-id", default="")
    ap.add_argument("--client-secret", default="")
    ap.add_argument("--client-json", default="", help="downloaded OAuth client_secret_*.json (preferred)")
    ap.add_argument(
        "--env-file",
        default="",
        help="credential destination (default: project .env; local pilot: .local/youtube-private-pilot/pilot.env)",
    )
    ap.add_argument("--save-code", default="", help="phase 1: consent then write auth code to FILE and exit")
    ap.add_argument("--exchange", default="", help="phase 2: read code file from --save-code and finish")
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

    if not args.client_id or not args.client_secret:
        # Reuse an already-configured OAuth client without placing secrets in
        # the shell history or process arguments. This is especially useful
        # when only a revoked refresh token needs replacement.
        from backend.app.config import Settings

        settings = Settings()
        args.client_id = args.client_id or settings.youtube_client_id
        args.client_secret = args.client_secret or settings.youtube_client_secret
    if not args.client_id or not args.client_secret:
        raise SystemExit(
            "provide --client-json or configure YOUTUBE_CLIENT_ID and "
            "YOUTUBE_CLIENT_SECRET before starting OAuth consent"
        )

    preflight(args.client_id)

    # ── phase 2: exchange saved code ────────────────────────────────────
    if args.exchange:
        import json as _json

        saved = _json.loads(open(args.exchange, encoding="utf-8").read())
        _finish_exchange(args.client_id, args.client_secret, saved["code"], args.env_file)
        return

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
    print("Opening browser for consent...\n" + url, flush=True)
    _open_consent_browser(url)
    srv.handle_request()  # wait for single redirect

    if _captured.get("error") or not _captured.get("code"):
        raise SystemExit(f"consent failed: {_captured}")

    if args.save_code:
        import json as _json

        with open(args.save_code, "w", encoding="utf-8") as f:
            _json.dump({"code": _captured["code"]}, f)
        print(f"[phase1] auth code saved to {args.save_code} — now run with --exchange {args.save_code}")
        return

    _finish_exchange(args.client_id, args.client_secret, _captured["code"], args.env_file)


def _finish_exchange(client_id: str, client_secret: str, code: str, env_file: str = "") -> None:
    r = httpx.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": REDIRECT,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=30,
    )
    if r.status_code != 200:
        try:
            msg = r.json().get("error_description", r.text[:200])
        except Exception:
            msg = r.text[:200]
        raise SystemExit(f"token exchange failed ({r.status_code}): {msg}")
    tok = r.json()
    if "refresh_token" not in tok:
        raise SystemExit(
            "no refresh_token returned — revoke the app at "
            "https://myaccount.google.com/permissions and rerun (needs prompt=consent)"
        )
    # Show WHICH account consented — wrong-account mistakes end here.
    try:
        who = httpx.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {tok['access_token']}"},
            timeout=20,
        ).json()
        print(f"[consent] authorised account: {who.get('email', '?')}")
    except Exception:
        pass
    env_path = (
        os.path.abspath(env_file)
        if env_file
        else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    )
    lines = {
        "YOUTUBE_CLIENT_ID": client_id,
        "YOUTUBE_CLIENT_SECRET": client_secret,
        "YOUTUBE_REFRESH_TOKEN": tok["refresh_token"],
    }
    existing = open(env_path, encoding="utf-8").read() if os.path.exists(env_path) else ""
    out = existing.rstrip("\n")
    for k, v in lines.items():
        import re as _re

        pat = _re.compile(rf"^{k}=.*$", _re.M)
        if pat.search(out):
            out = pat.sub(f"{k}={v}", out)
        else:
            out += ("\n" if out else "") + f"{k}={v}"
    with open(env_path, "w", encoding="utf-8") as f:
        f.write(out + "\n")
    print(f"[done] wrote {list(lines)} to {env_path}")
    print("verify: .\\venv\\Scripts\\python.exe scripts\\youtube_doctor.py")


if __name__ == "__main__":
    main()
