r"""YouTube credential DOCTOR — diagnoses every layer with REAL Google responses.

Run:  .\venv\Scripts\python.exe scripts\youtube_doctor.py [--client-id X --client-secret Y]

Layers checked (each = live HTTP evidence, no guessing):
  [1] env vars present?
  [2] GOOGLE_API_KEY -> is YouTube Data API v3 ENABLED on its project?
  [3] OAuth client_id -> does Google recognise it? (server-side consent probe)
  [4] refresh token -> does the token exchange actually work? (only if creds set)
  [5] resumable upload endpoint reachable + auth enforced
Exit code 0 only when every layer that CAN pass, passes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _yt_common import consent_page_rejects_client, classify_google_json, SA_REJECTION
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_INIT = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPE = "https://www.googleapis.com/auth/youtube.upload"

RESULTS: list[tuple[str, bool, str]] = []


def _get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _post(url: str, data: dict) -> tuple[int, str]:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def _post_auth(url: str, data: dict, token: str) -> tuple[int, str]:
    body = json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json; charset=UTF-8",
        "Authorization": f"Bearer {token}",
    })
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def record(name: str, ok: bool, detail: str) -> None:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")


def _load_dotenv() -> None:
    """Populate os.environ from repo .env without overriding real env vars."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


def main() -> None:
    _load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--client-id", default=os.getenv("YOUTUBE_CLIENT_ID", ""))
    ap.add_argument("--client-secret", default=os.getenv("YOUTUBE_CLIENT_SECRET", ""))
    ap.add_argument("--refresh-token", default=os.getenv("YOUTUBE_REFRESH_TOKEN", ""))
    ap.add_argument("--client-json", default="", help="check a downloaded Google JSON instead")
    args = ap.parse_args()

    if args.client_json:
        kind, data = classify_google_json(args.client_json)
        if kind == "service_account":
            print("[FAIL] credential type: " + SA_REJECTION.format(email=data.get("client_email", "?")))
            raise SystemExit(1)
        if kind == "oauth_client" and not args.client_id:
            args.client_id = data["client_id"]
            args.client_secret = data["client_secret"]
            print(f"[info] using OAuth client from JSON ({args.client_id[:28]}...)")

    # ── [1] env presence ────────────────────────────────────────────────
    have_key = bool(os.getenv("GOOGLE_API_KEY"))
    record(
        "[1] env vars",
        True,
        f"GOOGLE_API_KEY={'set' if have_key else 'MISSING'} | "
        f"YOUTUBE_CLIENT_ID={'set' if args.client_id else 'MISSING'} | "
        f"SECRET={'set' if args.client_secret else 'MISSING'} | "
        f"REFRESH_TOKEN={'set' if args.refresh_token else 'MISSING'}",
    )

    # ── [2] API key -> YouTube Data API enabled? ────────────────────────
    if have_key:
        code, body = _get(
            "https://www.googleapis.com/youtube/v3/videos?part=snippet&id=dQw4w9WgXcQ&key="
            + os.getenv("GOOGLE_API_KEY", "")
        )
        if code == 200:
            record("[2] YouTube Data API enabled (key)", True, "videos.list returned 200")
        else:
            msg = ""
            try:
                msg = json.loads(body)["error"]["message"]
            except Exception:
                msg = body[:160]
            record(
                "[2] YouTube Data API enabled (key)",
                False,
                f"HTTP {code}: {msg[:200]}  -> FIX: enable at "
                "https://console.developers.google.com/apis/api/youtube.googleapis.com?project=<key-project>",
            )
    else:
        record("[2] YouTube Data API enabled (key)", False, "no GOOGLE_API_KEY — skipped (optional)")

    # ── [3] OAuth client recognised by Google? ──────────────────────────
    if args.client_id:
        fmt_ok = args.client_id.endswith(".apps.googleusercontent.com")
        if not fmt_ok:
            record(
                "[3] OAuth client_id format",
                False,
                f"{args.client_id[:24]}... does not end with .apps.googleusercontent.com — "
                "this looks like an API key or wrong value. Create an OAUTH CLIENT ID "
                "(Credentials -> Create credentials -> OAuth client ID).",
            )
        else:
            q = urllib.parse.urlencode({
                "client_id": args.client_id, "redirect_uri": "http://localhost:8765",
                "response_type": "code", "scope": SCOPE, "access_type": "offline",
            })
            code, body = _get(f"{AUTH_URL}?{q}")
            known = not consent_page_rejects_client(body)
            record(
                "[3] OAuth client recognised",
                known,
                ("Google accepts this client_id" if known else
                 "Error 401 invalid_client — client_id unknown to Google. Either a typo, "
                 "or the OAuth client lives in a DIFFERENT project than the one where you "
                 "enabled YouTube Data API. FIX: same project -> APIs & Services -> Credentials "
                 "-> Create OAuth client ID."),
            )
    else:
        record("[3] OAuth client recognised", False, "no client_id supplied — run setup_youtube_oauth.py")

    # ── [4] refresh token exchange ──────────────────────────────────────
    if args.client_id and args.client_secret and args.refresh_token:
        code, body = _post(TOKEN_URL, {
            "client_id": args.client_id, "client_secret": args.client_secret,
            "refresh_token": args.refresh_token, "grant_type": "refresh_token",
        })
        if code == 200 and "access_token" in body:
            record("[4] refresh token exchange", True, "got access_token — upload authorisation LIVE")
        else:
            err = ""
            try:
                err = json.loads(body)["error"]
            except Exception:
                err = body[:120]
            hint = {
                "invalid_grant": "token revoked/expired — rerun setup_youtube_oauth.py (prompt=consent)",
                "invalid_client": "client_id/secret mismatch with the token's original project",
            }.get(err, "see Google error docs")
            record("[4] refresh token exchange", False, f"HTTP {code} {err} — {hint}")
    else:
        record("[4] refresh token exchange", False, "skipped — need CLIENT_ID+SECRET+REFRESH_TOKEN together")

    # ── [5] upload endpoint reachable ───────────────────────────────────
    code, body = _post(UPLOAD_INIT + "?uploadType=resumable&part=snippet,status",
                       {"snippet": {"title": "probe"}, "status": {"privacyStatus": "private"}})
    ok5 = code == 401
    record("[5] resumable upload endpoint", ok5,
           f"HTTP {code} ({'auth enforced as documented' if ok5 else 'unexpected'})")

    # ── [6] LIVE init with real token (catches api-disabled / no-channel) ──
    if args.client_id and args.client_secret and args.refresh_token:
        code4, body4 = _post(TOKEN_URL, {
            "client_id": args.client_id, "client_secret": args.client_secret,
            "refresh_token": args.refresh_token, "grant_type": "refresh_token",
        })
        if code4 == 200:
            tok = json.loads(body4)["access_token"]
            code6, body6 = _post(
                UPLOAD_INIT + "?uploadType=resumable&part=snippet,status",
                {"snippet": {"title": "probe"}, "status": {"privacyStatus": "private"}},
            ) if False else _post_auth(UPLOAD_INIT + "?uploadType=resumable&part=snippet,status",
                                       {"snippet": {"title": "probe"}, "status": {"privacyStatus": "private"}},
                                       tok)
            if code6 == 200:
                record("[6] LIVE upload init", True, "session created — READY TO UPLOAD")
            else:
                reason = ""
                try:
                    reason = json.loads(body6)["error"]["errors"][0]["reason"]
                except Exception:
                    reason = body6[:120]
                hint = {
                    "youtubeSignupRequired":
                        "the consented Google account has NO YouTube channel — "
                        "rerun setup_youtube_oauth.py and pick the account that owns your channel",
                    "forbidden": "YouTube Data API v3 likely not enabled on the OAuth client's project "
                                 "(enable via console link in check [2], using THAT project)",
                }.get(reason, "see message")
                record("[6] LIVE upload init", False, f"HTTP {code6} {reason} — {hint}")
        else:
            record("[6] LIVE upload init", False, "skipped — token exchange failed above")

    failed = [n for n, ok, _ in RESULTS if not ok]
    print("\n== SUMMARY ==")
    print("ALL-GREEN — ready to publish" if not failed else f"BLOCKERS ({len(failed)}): " + "; ".join(failed))
    raise SystemExit(0 if not failed else 1)


if __name__ == "__main__":
    main()
