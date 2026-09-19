"""Error path tests for automation/meta_poster.py.

Each test pins a contract on what the script does when an upstream
Meta API call returns an error response (401, 5xx, 429, malformed
account, partial campaign creation). All tests use httpx mock
transport so they work in CI without live Meta creds.

RED cases (this commit):
  1. test_detects_401_and_exits_nonzero: 401 from Meta -> script
     should return a non-zero exit code and a refusal-like message
     that tells the operator their token is expired. Today the
     script just returns {"ok": False, "response": ...} and exits 0.
  2. test_rejects_malformed_account_id: META_AD_ACCOUNT_ID not in
     act_NNN format -> script should refuse before calling Meta,
     not waste a request. Today the script doesn't validate at all.
  3. test_retries_on_5xx: 503 from Meta -> script should retry once
     before failing. Today it surfaces the 5xx and stops.
  4. test_honors_429_retry_after: 429 with Retry-After header ->
     script should surface the hint, not proceed. Today the 429 is
     treated as a generic 5xx.
  5. test_orphan_campaign_when_adset_fails: campaign created OK,
     adset 400 -> the campaign is live on Meta dashboard but
     adset is not. The script should warn "orphan campaign" so the
     operator can clean up via Ads Manager. Today the campaign is
     just abandoned silently.
  6. test_orphan_adset_when_ad_fails: adset OK, ad 400 -> same as
     above. Today the adset is abandoned silently.
  7. test_post_to_page_surfaces_401: post_to_page returns 401 from
     Meta -> function should add a hint to the response so the
     caller knows it's a token issue. Today the response is the
     raw Meta JSON with no hint.
  8. test_post_to_page_surfaces_5xx: post_to_page returns 5xx ->
     same shape; today the response is the raw error body.

The fix (commit 9) introduces _validate_account_id, _detect_meta_error,
and a retry helper. The tests then become GREEN.
"""
import pytest
from unittest.mock import patch


def _canned_response(url: str, kw: dict, *, status_code: int = 200, body: dict | None = None,
                    retry_after: int | None = None) -> object:
    """Build a Response-like object the script can .json() on.

    The optional retry_after populates the Retry-After header so
    test_honors_429_retry_after can assert on its presence.
    """
    captured = {"status_code": status_code, "retry_after": retry_after, "body": body}

    class _Resp:
        status_code = captured["status_code"]
        text = "{}"
        headers = {"Retry-After": str(captured["retry_after"])} if captured["retry_after"] is not None else {}

        def raise_for_status(self):
            if 400 <= self.status_code < 600:
                # We don't actually raise here; callers check status_code
                pass

        def json(self_inner):
            return captured["body"] if captured["body"] is not None else {"id": "fake_123"}

    return _Resp()


def _patch_httpx(monkeypatch, recorder: list[dict]):
    """Replace httpx.post so meta_poster sees canned responses.

    The recorder collects every call the script makes (url + params)
    so tests can assert the call shape (e.g. did the script retry?
    did it short-circuit on a malformed account id?).
    """
    import httpx as _httpx
    monkeypatch.setattr(_httpx, "post", lambda url, **kw: recorder.append(
        {"url": url, "params": kw.get("params", {})}
    ) or _canned_response(url, kw, status_code=200, body={"id": "ok_1"}))


# ── 1: 401 detection on ad campaign build ────────────────────────────

def test_ad_build_detects_401_and_returns_refusal(monkeypatch):
    """When Meta returns 401 (token expired), the script must surface
    a refusal-like result, not silently log 'ok: False' and exit 0.
    The operator running this in cron needs to know the script ran
    AND the call was rejected for a recoverable reason (token).
    """
    import httpx as _httpx

    def _fake_post(url, **kw):
        return _canned_response(url, kw, status_code=401, body={
            "error": {"message": "Invalid OAuth access token", "code": 190}
        })

    monkeypatch.setenv("META_ACCESS_TOKEN", "expired")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setattr(_httpx, "post", _fake_post)

    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert result["ok"] is False
    # 401 must be detectable: the result should either have a
    # `http_status` key (new) or a marker string the operator
    # greps for. Today it has neither.
    assert result.get("http_status") == 401 or "401" in str(result).lower() or "expired" in str(result).lower(), (
        f"401 must be surfaced in result; got: {result!r}"
    )


# ── 2: malformed account id validation ──────────────────────────────

def test_ad_build_rejects_malformed_account_id(monkeypatch, capsys):
    """META_AD_ACCOUNT_ID must look like act_<digits>. Anything else
    wastes an API call. Today the script does no validation."""
    import httpx as _httpx

    # Sentinel: this MUST NOT be called if validation works.
    called = {"n": 0}

    def _sentinel(url, **kw):
        called["n"] += 1
        return _canned_response(url, kw, status_code=200, body={"id": "ok"})

    monkeypatch.setenv("META_ACCESS_TOKEN", "ok")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "NOT-A-VALID-ID")
    monkeypatch.setattr(_httpx, "post", _sentinel)

    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert called["n"] == 0, (
        f"build_ad_campaign must short-circuit on malformed account id, "
        f"made {called['n']} calls; result: {result!r}"
    )
    assert result["ok"] is False
    assert "act_" in (result.get("reason") or "").lower() or "act_" in str(result).lower() or "format" in str(result).lower(), (
        f"reason should mention the expected act_<digits> format; got: {result!r}"
    )


# ── 3: 5xx retry ────────────────────────────────────────────────────

def test_ad_build_retries_once_on_5xx(monkeypatch):
    """A transient 503 from Meta should be retried once before
    failing. Today the script surfaces the first error and stops.
    Pinning the retry behavior protects against transient network
    blips failing the daily cron for no good reason."""
    import httpx as _httpx

    attempts = {"n": 0}

    def _maybe_retry(url, **kw):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return _canned_response(url, kw, status_code=503, body={"error": "transient"})
        return _canned_response(url, kw, status_code=200, body={"id": "ok_retry"})

    monkeypatch.setenv("META_ACCESS_TOKEN", "ok")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setattr(_httpx, "post", _maybe_retry)

    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert attempts["n"] >= 2, (
        f"5xx must trigger a retry; got {attempts['n']} attempts, result: {result!r}"
    )
    # The retry should land on a successful response.
    assert result["ok"] is True or result.get("campaign_id") == "ok_retry", (
        f"second attempt should succeed; result: {result!r}"
    )


# ── 4: 429 with Retry-After ────────────────────────────────────────

def test_ad_build_surfaces_429_retry_after(monkeypatch):
    """When Meta returns 429 + Retry-After header (rate limit),
    the script should surface that hint so the operator can
    decide whether to back off the cron schedule. Today the 429
    is indistinguishable from any other 5xx in the returned dict."""
    import httpx as _httpx

    def _too_many(url, **kw):
        return _canned_response(url, kw, status_code=429, body={"error": "rate-limited"}, retry_after=300)

    monkeypatch.setenv("META_ACCESS_TOKEN", "ok")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setattr(_httpx, "post", _too_many)

    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert result["ok"] is False
    # Result must carry the Retry-After hint as a dedicated field
    # (operator greps logs for this). Loose match on "rate" was the
    # old test; tightening because that's what makes GREEN meaningful
    # (a body that incidentally contains "rate" would have passed).
    assert result.get("retry_after") is not None or result.get("http_status") == 429, (
        f"429 + Retry-After must be surfaced as retry_after or http_status; got: {result!r}"
    )


# ── 5: orphan campaign when adset fails ────────────────────────────

def test_ad_build_warns_on_orphan_campaign_when_adset_fails(monkeypatch):
    """If campaign POST succeeds but adset POST fails, the campaign
    is live on Meta's dashboard (PAUSED) but no adset exists. The
    script must warn the operator so they can delete the orphan
    via Ads Manager. Today the campaign is silently abandoned."""
    import httpx as _httpx

    def _campaign_ok_adset_fail(url, **kw):
        if url.endswith("/campaigns"):
            return _canned_response(url, kw, status_code=200, body={"id": "camp_orphan_1"})
        if url.endswith("/adsets"):
            return _canned_response(url, kw, status_code=400, body={"error": "adset invalid"})
        return _canned_response(url, kw, status_code=200, body={"id": "fallback"})

    monkeypatch.setenv("META_ACCESS_TOKEN", "ok")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setattr(_httpx, "post", _campaign_ok_adset_fail)

    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert result["ok"] is False
    # Result must mention "orphan" so the operator can grep logs and
    # clean up via Ads Manager.
    assert "orphan" in str(result).lower() or "camp_orphan_1" in str(result), (
        f"orphan campaign must be flagged; got: {result!r}"
    )


# ── 6: orphan adset when ad fails ──────────────────────────────────

def test_ad_build_warns_on_orphan_adset_when_ad_fails(monkeypatch):
    """If campaign + adset both succeed but ad POST fails, the adset
    is live on Meta's dashboard but no ad. Same orphan-surfacing
    contract as test 5."""
    import httpx as _httpx

    def _stages(url, **kw):
        if url.endswith("/campaigns"):
            return _canned_response(url, kw, status_code=200, body={"id": "camp_2"})
        if url.endswith("/adsets"):
            return _canned_response(url, kw, status_code=200, body={"id": "adset_orphan_2"})
        if url.endswith("/adcreatives"):
            return _canned_response(url, kw, status_code=200, body={"id": "creative_2"})
        if url.endswith("/ads"):
            return _canned_response(url, kw, status_code=400, body={"error": "ad invalid"})
        return _canned_response(url, kw, status_code=200, body={"id": "fallback"})

    monkeypatch.setenv("META_ACCESS_TOKEN", "ok")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setattr(_httpx, "post", _stages)

    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert result["ok"] is False
    # Result must surface the orphan adset id so the operator can
    # find and delete it via Ads Manager. The contract is a
    # dedicated `orphan_adset_id` field (mirrors `orphan_campaign_id`
    # for the earlier failure point). Future work could consolidate
    # into a list; for now we pin the field that exists.
    assert result.get("orphan_adset_id") == "adset_orphan_2", (
        f"orphan_adset_id must be 'adset_orphan_2'; got: {result!r}"
    )


# ── 7: post_to_page 401 surface ─────────────────────────────────────

def test_post_to_page_surfaces_401(monkeypatch):
    """post_to_page must surface 401 in the returned dict so the
    caller (run_daily) can log a meaningful error. Today the
    response is the raw Meta JSON without an http_status key."""
    import httpx as _httpx

    def _unauthorized(url, **kw):
        return _canned_response(url, kw, status_code=401, body={
            "error": {"message": "Invalid OAuth access token", "code": 190}
        })

    monkeypatch.setenv("META_PAGE_TOKEN", "expired")
    monkeypatch.setattr(_httpx, "post", _unauthorized)

    from automation.meta_poster import post_to_page

    result = post_to_page("hello")
    assert result["ok"] is False
    # Today the result has only {"ok": False, "response": {<Meta JSON>}}
    # and no way for the caller to distinguish 401 from a 4xx form
    # validation error. The fix should add http_status.
    assert result.get("http_status") == 401 or "401" in str(result), (
        f"post_to_page must surface 401; got: {result!r}"
    )


# ── 8: post_to_page 5xx surface ────────────────────────────────────

def test_post_to_page_surfaces_5xx(monkeypatch):
    """Same as test 7 but for 5xx. The caller needs to know
    whether to retry (transient) vs hard-fail (4xx)."""
    import httpx as _httpx

    def _server_error(url, **kw):
        return _canned_response(url, kw, status_code=500, body={"error": "internal"})

    monkeypatch.setenv("META_PAGE_TOKEN", "ok")
    monkeypatch.setattr(_httpx, "post", _server_error)

    from automation.meta_poster import post_to_page

    result = post_to_page("hello")
    assert result["ok"] is False
    assert result.get("http_status") == 500 or "500" in str(result), (
        f"post_to_page must surface 5xx; got: {result!r}"
    )


def test_ad_build_rejects_budget_above_configured_cap_before_http(monkeypatch):
    """A typo in the spend amount must fail closed before campaign creation."""
    monkeypatch.setenv("META_ACCESS_TOKEN", "ok")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setenv("META_DAILY_BUDGET", "50000")
    monkeypatch.setenv("META_DAILY_BUDGET_MAX", "30000")
    called = {"n": 0}

    def _sentinel(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("budget validation must happen before HTTP")

    import httpx as _httpx

    monkeypatch.setattr(_httpx, "post", _sentinel)
    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert result["ok"] is False
    assert result.get("category") == "input"
    assert "budget" in result.get("reason", "").lower()
    assert called["n"] == 0


def test_ad_build_uses_configured_budget(monkeypatch):
    """The bounded budget is the amount sent to the ad-set API."""
    monkeypatch.setenv("META_ACCESS_TOKEN", "ok")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setenv("META_DAILY_BUDGET", "1200")
    monkeypatch.setenv("META_DAILY_BUDGET_MAX", "30000")
    calls: list[dict] = []

    def _fake_post(url, **kwargs):
        calls.append({"url": url, "params": kwargs.get("params", {})})
        ids = {
            "/campaigns": "camp_1",
            "/adsets": "adset_1",
            "/adcreatives": "creative_1",
            "/ads": "ad_1",
        }
        for suffix, value in ids.items():
            if url.endswith(suffix):
                return _canned_response(url, kwargs, body={"id": value})
        return _canned_response(url, kwargs, body={"id": "fallback"})

    import httpx as _httpx

    monkeypatch.setattr(_httpx, "post", _fake_post)
    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=False)
    assert result["ok"] is True
    adset = next(call for call in calls if call["url"].endswith("/adsets"))
    assert adset["params"]["daily_budget"] == 1200


def test_ad_build_dry_run_never_calls_meta(monkeypatch):
    """A paused preview must not create a remote campaign resource."""
    monkeypatch.setenv("META_ACCESS_TOKEN", "configured-for-preview")
    monkeypatch.setenv("META_AD_ACCOUNT_ID", "act_123")
    monkeypatch.setenv("META_DAILY_BUDGET", "1200")
    monkeypatch.setenv("META_DAILY_BUDGET_MAX", "30000")

    import httpx as _httpx

    monkeypatch.setattr(
        _httpx,
        "post",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("dry-run contacted Meta")),
    )
    from automation.meta_poster import build_ad_campaign

    result = build_ad_campaign(dry_run=True)
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["daily_budget"] == 1200
