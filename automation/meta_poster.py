"""
Meta poster + Ads builder.

- Post to a Facebook Page (Graph API) — works with a Page access token.
- Create Meta Ads campaigns (campaign -> ad set -> ad) via the Marketing API.
  DRY-RUN by default: prints everything it would create; pass --live --yes
  with real tokens + an ad account to actually launch (spends money).

Tokens come from the environment (never commit them):
    META_PAGE_TOKEN      — Page access token (posting)
    META_AD_ACCOUNT_ID   — e.g. act_123456789 (ads)
    META_ACCESS_TOKEN    — ads_management token (ads)
"""
import argparse
import os
import sys
import time


def _classify_http(status: int) -> str:
    """Classify a Meta HTTP status into a category the operator can grep.

    - 'ok'     : 2xx
    - 'auth'   : 401 / 190 (token expired / OAuth error)
    - 'retry'  : 5xx (transient — caller should retry)
    - 'rate'   : 429 (rate limit; honour Retry-After)
    - 'input'  : 4xx other than 401/429 (don't retry)
    """
    if 200 <= status < 300:
        return "ok"
    if status == 401 or status == 403:
        return "auth"
    if status == 429:
        return "rate"
    if 500 <= status < 600:
        return "retry"
    if 400 <= status < 500:
        return "input"
    return "unknown"


def _post_with_retry(url: str, *, params: dict, max_retries_5xx: int = 1, timeout: int = 30) -> dict:
    """POST with a single 5xx retry. Returns the raw httpx response as a
    dict (so the caller can read .status_code and .json()).

    The retry is intentionally minimal: 1 attempt, no backoff. The
    30s timeout means worst-case wall time is ~60s. The function does
    NOT retry on 4xx (the operator is misusing the API) or 429 (the
    Retry-After header needs to be honoured, which is the caller's job).
    """
    import httpx
    last_exc: Exception | None = None
    last_status = 0
    for attempt in range(max_retries_5xx + 1):
        try:
            r = httpx.post(url, params=params, timeout=timeout)
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries_5xx:
                continue
            return {"_exc": True, "http_status": 0, "data": None, "last_exc": repr(exc)}
        if r.status_code < 500:
            return {"_exc": False, "http_status": r.status_code, "data": r.json(), "raw_text": r.text[:500]}
        # 5xx: retry once.
        last_status = r.status_code
        last_exc = RuntimeError(f"{r.status_code} on {url}")
    return {
        "_exc": False,
        "http_status": last_status,
        "data": None,
        "raw_text": "",
        "last_exc": repr(last_exc) if last_exc else "",
    }


def _validate_account(account: str) -> str | None:
    """Return None if ``account`` looks like ``act_<digits>``; an error
    message otherwise. Fails fast before any HTTP call so a typo in
    the env doesn't burn an API call."""
    if not account:
        return "META_AD_ACCOUNT_ID not set"
    if not account.startswith("act_"):
        return f"META_AD_ACCOUNT_ID must start with 'act_', got {account!r}"
    suffix = account[4:]
    if not suffix.isdigit():
        return f"META_AD_ACCOUNT_ID must be 'act_<digits>', got {account!r}"
    return None


def _daily_budget() -> tuple[int | None, str | None]:
    """Read and validate the ad-set daily budget before any HTTP call.

    Values are in Meta's smallest currency unit, matching the existing
    ``daily_budget`` request field. A separate ceiling makes an accidental
    environment/configuration change fail closed instead of spending more
    than the operator intended.
    """
    raw_budget = os.environ.get("META_DAILY_BUDGET", "30000")
    raw_cap = os.environ.get("META_DAILY_BUDGET_MAX", "30000")
    try:
        budget = int(raw_budget)
        cap = int(raw_cap)
    except (TypeError, ValueError):
        return None, "META_DAILY_BUDGET and META_DAILY_BUDGET_MAX must be integers"
    if budget <= 0 or cap <= 0:
        return None, "META_DAILY_BUDGET and META_DAILY_BUDGET_MAX must be positive"
    if budget > cap:
        return None, f"META_DAILY_BUDGET {budget} exceeds configured cap {cap}"
    return budget, None


def post_to_page(body: str) -> dict:
    """Publish a text post to the configured Facebook Page.

    Result dict (per pilot spec):
      ok     : True/False
      reason : str | absent (only when ok=False AND we never reached
                the API: missing token, network unreachable, etc.)
      http_status : int | absent (always set when we did reach the
                    API; the operator greps on this for 401/5xx)
      response    : parsed JSON body from Meta (when we got one)
      raw_text    : truncated text body (when JSON parse failed)
      category    : 'ok' | 'auth' | 'rate' | 'retry' | 'input' | 'unknown'
    """
    import httpx

    token = os.environ.get("META_PAGE_TOKEN", "")
    if not token:
        return {"ok": False, "reason": "META_PAGE_TOKEN not set"}

    try:
        r = httpx.post(
            "https://graph.facebook.com/v23.0/me/feed",
            params={"message": body, "access_token": token},
            timeout=30,
        )
    except Exception as exc:
        return {
            "ok": False,
            "http_status": 0,
            "category": "unknown",
            "reason": f"network: {exc!r}",
        }
    data: dict | None = None
    raw_text = ""
    try:
        data = r.json()
    except Exception:
        raw_text = r.text[:500]
    return {
        "ok": r.status_code == 200,
        "http_status": r.status_code,
        "category": _classify_http(r.status_code),
        "response": data,
        "raw_text": raw_text,
    }


def build_ad_campaign(dry_run: bool = True) -> dict:
    """Create a Conversions campaign for the prompt pack (dry-run default).

    Per pilot spec (Commits 8+9): validates act_NNN format, retries 5xx
    once, detects 401, surfaces orphan campaign/adset. Returns a dict
    with ``ok``, ``http_status``, ``category``, and (on partial success)
    ``orphan_campaign_id`` / ``orphan_adset_id`` so the operator can
    clean up via Ads Manager UI.
    """
    account = os.environ.get("META_AD_ACCOUNT_ID", "")
    token = os.environ.get("META_ACCESS_TOKEN", "")

    daily_budget, budget_err = _daily_budget()
    if budget_err is not None:
        return {"ok": False, "category": "input", "reason": budget_err}

    account_err = _validate_account(account)
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "category": "ok",
            "http_status": 0,
            "status": "PAUSED",
            "daily_budget": daily_budget,
            "account_configured": account_err is None,
            "token_configured": bool(token),
            "preview": {
                "campaign": "Ai Factory - Prompt Pack Conversions (auto)",
                "adset": "Auto AdSet - TH 22-45",
                "ad": "Auto Ad - Prompt Pack 149",
            },
        }

    if account_err is not None:
        return {"ok": False, "reason": account_err}
    if not token:
        return {"ok": False, "reason": "META_ACCESS_TOKEN not set"}

    base = f"https://graph.facebook.com/v23.0/{account}"

    # 1. Campaign
    campaign_resp = _post_with_retry(
        f"{base}/campaigns",
        params={
            "name": "Ai Factory - Prompt Pack Conversions (auto)",
            "objective": "OUTCOME_SALES",
            "status": "PAUSED" if dry_run else "ACTIVE",
            "special_ad_categories": "[]",
            "access_token": token,
        },
    )
    if campaign_resp["_exc"]:
        return {
            "ok": False,
            "category": "unknown",
            "http_status": 0,
            "reason": f"network on /campaigns: {campaign_resp['last_exc']}",
        }
    if campaign_resp["http_status"] != 200 or "id" not in (campaign_resp["data"] or {}):
        return {
            "ok": False,
            "category": _classify_http(campaign_resp["http_status"]),
            "http_status": campaign_resp["http_status"],
            "response": campaign_resp["data"],
            "raw_text": campaign_resp["raw_text"],
        }
    campaign_id = campaign_resp["data"]["id"]

    # 2. Ad set
    adset_resp = _post_with_retry(
        f"{base}/adsets",
        params={
            "name": "Auto AdSet - TH 22-45",
            "campaign_id": campaign_id,
            "billing_event": "IMPRESSIONS",
            "optimization_goal": "OFFSITE_CONVERSIONS",
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "daily_budget": daily_budget,
            "status": "PAUSED" if dry_run else "ACTIVE",
            "targeting": '{"geo_locations":{"countries":["TH"]},"age_min":22,"age_max":45}',
            "access_token": token,
        },
    )
    if adset_resp["_exc"]:
        return {
            "ok": False,
            "category": "unknown",
            "http_status": 0,
            "reason": f"network on /adsets: {adset_resp['last_exc']}",
            "orphan_campaign_id": campaign_id,  # <-- operator must delete
        }
    if adset_resp["http_status"] != 200 or "id" not in (adset_resp["data"] or {}):
        return {
            "ok": False,
            "category": _classify_http(adset_resp["http_status"]),
            "http_status": adset_resp["http_status"],
            "response": adset_resp["data"],
            "raw_text": adset_resp["raw_text"],
            "orphan_campaign_id": campaign_id,
        }
    adset_id = adset_resp["data"]["id"]

    # 3. Creative
    import json as _json

    creative_resp = _post_with_retry(
        f"{base}/adcreatives",
        params={
            "name": "Auto Creative - Prompt Pack",
            "object_story_spec": _json.dumps({
                "page_id": os.environ.get("META_PAGE_ID", ""),
                "link_data": {
                    "link": "https://graxia-os-funnel.vercel.app/products",
                    "message": "50 พรอมต์ AI ภาษาไทย ใช้ทำงานจริง เริ่มต้น 149 บาท",
                    "name": "AI Prompt Pack เริ่มต้น — Ai Factory",
                    "description": "เขียนคอนเทนต์ ทำงานออฟฟิศ วางแผนธุรกิจ พร้อมวิธีปรับใช้",
                },
            }),
            "access_token": token,
        },
    )
    if creative_resp["_exc"] or creative_resp["http_status"] != 200 or "id" not in (creative_resp["data"] or {}):
        return {
            "ok": False,
            "category": _classify_http(creative_resp.get("http_status", 0)),
            "http_status": creative_resp.get("http_status", 0),
            "response": creative_resp.get("data"),
            "raw_text": creative_resp.get("raw_text", ""),
            "orphan_campaign_id": campaign_id,
            "orphan_adset_id": adset_id,
        }
    creative_id = creative_resp["data"]["id"]

    # 4. Ad
    ad_resp = _post_with_retry(
        f"{base}/ads",
        params={
            "name": "Auto Ad - Prompt Pack 149",
            "adset_id": adset_id,
            "creative": _json.dumps({"creative_id": creative_id}),
            "status": "PAUSED" if dry_run else "ACTIVE",
            "access_token": token,
        },
    )
    return {
        "ok": "id" in (ad_resp.get("data") or {}),
        "http_status": ad_resp.get("http_status", 0),
        "category": _classify_http(ad_resp.get("http_status", 0)),
        "campaign_id": campaign_id,
        "adset_id": adset_id,
        "ad": ad_resp.get("data"),
        "raw_text": ad_resp.get("raw_text", ""),
        "orphan_campaign_id": campaign_id if "id" not in (ad_resp.get("data") or {}) else None,
        "orphan_adset_id": adset_id if "id" not in (ad_resp.get("data") or {}) else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--post", help="post this text to the FB page")
    parser.add_argument("--ads", action="store_true", help="build ad campaign")
    parser.add_argument("--live", action="store_true", help="actually launch (spends money)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="preview a post without calling Meta; ads are dry-run by default",
    )
    # Confirmation gate: --ads --live spends real money. Require an
    # explicit --yes (or set META_POSTER_CONFIRM_LIVE=1 in CI) so a cron
    # job that forgets to pass --yes fails closed instead of launching
    # an unintended campaign.
    parser.add_argument(
        "--yes",
        action="store_true",
        help="confirm --live actions (required for any non-dry-run)",
    )
    args = parser.parse_args()

    if args.live and args.dry_run:
        print("REFUSED: --live and --dry-run are mutually exclusive.", file=sys.stderr)
        return 2

    if args.live and not args.yes and not os.environ.get("META_POSTER_CONFIRM_LIVE"):
        print(
            "REFUSED: --live requires --yes or META_POSTER_CONFIRM_LIVE=1. "
            "Re-run with --yes to confirm (this call spends real money).",
            file=sys.stderr,
        )
        return 2

    if args.post and not args.live and not args.dry_run:
        print(
            "REFUSED: --post requires --live --yes for a real post, or --dry-run "
            "to preview without contacting Meta.",
            file=sys.stderr,
        )
        return 2

    rc = 0
    if args.post:
        result = (
            {
                "ok": True,
                "dry_run": True,
                "chars": len(args.post),
                "preview": args.post[:500],
            }
            if args.dry_run
            else post_to_page(args.post)
        )
        print("POST DRY-RUN:" if args.dry_run else "POST:", result)
        # Surface operator-relevant signals in stdout. 401 -> exit 1
        # so cron fires alert; 5xx -> exit 1 (transient, retry).
        if not result["ok"]:
            rc = 1
    if args.ads:
        result = build_ad_campaign(dry_run=not args.live)
        print("ADS:", result)
        if not result["ok"]:
            rc = 1
    if not args.post and not args.ads:
        parser.print_help()
        return 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
