"""REAL-NETWORK YouTube probe — honest evidence of what works without OAuth creds.

Run:  .\venv\Scripts\python.exe scripts\probe_youtube_live.py

Checks:
  1. GOOGLE_API_KEY -> youtube.v3/videos.list  (read-only; needs API enabled)
  2. oauth2 token endpoint reachable + structured error on bad grant (no secrets sent)
  3. resumable upload init WITHOUT auth -> expect structured 401 (endpoint exists)
"""
import json
import os
import sys
import urllib.request
import urllib.error

sys.path.insert(0, r"C:\auto-post")


def _req(url: str, data: bytes | None = None, headers: dict | None = None) -> tuple[int, str]:
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main() -> None:
    key = os.getenv("GOOGLE_API_KEY", "")

    print("== [1] videos.list with GOOGLE_API_KEY (real request) ==")
    code, body = _req(
        "https://www.googleapis.com/youtube/v3/videos?part=snippet&id=dQw4w9WgXcQ&key=" + key
    )
    ok1 = code == 200
    print(f"HTTP {code} -> {'PASS' if ok1 else 'BLOCKED (enable YouTube Data API on the key project)'}")
    print(json.dumps(json.loads(body).get("error", {}).get("message", "ok"), ensure_ascii=False)[:160])

    print("\n== [2] oauth2 token endpoint (bad grant, no real secrets) ==")
    data = urllib.parse.urlencode(
        {"client_id": "probe-invalid", "client_secret": "probe-invalid",
         "refresh_token": "probe-invalid", "grant_type": "refresh_token"}
    ).encode()
    code, body = _req("https://oauth2.googleapis.com/token", data=data,
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    err = json.loads(body).get("error", "")
    ok2 = code in (400, 401) and err in ("invalid_client", "invalid_grant")
    print(f"HTTP {code} error={err!r} -> {'PASS (endpoint live, contract as documented)' if ok2 else 'UNEXPECTED'}")

    print("\n== [3] resumable upload init without auth (expect structured 401) ==")
    payload = json.dumps({"snippet": {"title": "probe"}, "status": {"privacyStatus": "private"}}).encode()
    code, body = _req(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=payload,
        headers={"Content-Type": "application/json; charset=UTF-8"},
    )
    msg = ""
    try:
        msg = json.loads(body)["error"]["message"]
    except Exception:
        msg = body[:120]
    ok3 = code == 401
    print(f"HTTP {code} -> {'PASS (upload endpoint live; auth enforced)' if ok3 else 'UNEXPECTED'} :: {msg[:140]}")

    print("\nSUMMARY:", "PROBE_OK" if (ok2 and ok3) else "PROBE_PARTIAL",
          "| uploads need YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN (scope youtube.upload)")


if __name__ == "__main__":
    main()
