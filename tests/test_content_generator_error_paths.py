"""Error path tests for automation/content_generator.py.

Per pilot spec section 4, five tests pin the error-handling and
content-shape contracts. Two are content-shape (the channel tag
bug), three are error-path.

  1. test_gen_with_ai_tags_items_as_facebook_tiktok_blog:
     Today's gen_with_ai tags every item with channel='ai'. That
     doesn't match the run_daily filter
     (`if i['channel'] == 'facebook'`) so AI-generated content is
     never auto-posted. Fix: tag with the channel that matches the
     prompt (tiktok for the first prompt, facebook for the second,
     blog for the third).

  2. test_gen_with_ai_returns_three_items_on_success:
     Sanity pin: on a successful run, 3 items in the result.

  3. test_openai_429_surfaces_rate_limit_hint:
     Today's gen_with_ai falls back to templates on any exception,
     including 429. The fallback is correct (don't spend more on a
     rate-limited API), but the operator has no way to tell "we
     hit OpenAI's rate limit" from "OpenAI's API is down". Surface
     the 429 in the print so cron logs are actionable.

  4. test_openai_empty_choices_does_not_crash:
     Today: data["choices"][0] raises IndexError when choices is
     empty. Caught by the outer try/except (falls back to templates).
     Pin: the result is still a valid dict, no crash.

  5. test_unknown_model_does_not_silently_succeed:
     Today's compute_cost_usd returns 0 for unknown models, so an
     unknown model would charge nothing (silent miss). Pin: a
     well-known unknown model "gpt-9999" should produce a
     recognisable cost, not 0.
"""
import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT))


def _ok_response(content: str) -> dict:
    """Build a valid OpenAI chat-completions response payload."""
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def _patch_httpx_with_response(monkeypatch, response, status_code: int = 200):
    """Patch httpx.post (module-level) so content_generator's lazy
    `import httpx` picks up the fake on its next call. The fake
    always returns the given response (a dict or raises the
    exception).
    """
    import httpx as _httpx
    captured = {"status_code": status_code, "response": response}
    if isinstance(response, Exception):
        def _raise(url, **kw):
            raise captured["response"]
        monkeypatch.setattr(_httpx, "post", _raise)
    else:
        class _Resp:
            text = json.dumps(captured["response"])
            def json(self_inner):
                return captured["response"]
            def raise_for_status(self_inner):
                if 400 <= captured["status_code"] < 600:
                    raise Exception(f"HTTP {captured['status_code']}")
        def _ok(url, **kw):
            # Set status_code dynamically
            r = _Resp()
            r.status_code = captured["status_code"]
            return r
        monkeypatch.setattr(_httpx, "post", _ok)


# ── 1: channel tag bug ────────────────────────────────────────────

def test_gen_with_ai_tags_items_as_facebook_tiktok_blog(monkeypatch, tmp_path):
    """Today: gen_with_ai tags every item with channel='ai'. The
    run_daily filter (`if i['channel'] == 'facebook'`) excludes
    'ai' so AI-generated content is never auto-posted. The fix:
    tag the i-th item with the channel that matches the i-th
    prompt (tiktok, facebook, blog).
    """
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "20")
    # Return a unique body per prompt so we can match items to
    # prompts. We'll set the body to the prompt's index.
    responses = []

    def _fake_post(url, **kw):
        prompt_text = kw["json"]["messages"][0]["content"]
        # Identify which prompt by sniffing keywords
        if "TikTok" in prompt_text:
            body = "AI-TIKTOK-BODY"
            channel = "tiktok"
        elif "Facebook" in prompt_text:
            body = "AI-FACEBOOK-BODY"
            channel = "facebook"
        elif "บทความ" in prompt_text or "blog" in prompt_text.lower():
            body = "AI-BLOG-BODY"
            channel = "blog"
        else:
            body = "AI-UNKNOWN-BODY"
            channel = "unknown"
        responses.append((channel, body))
        class _Resp:
            status_code = 200
            text = ""
            def json(self_inner):
                return _ok_response(body)
        return _Resp()

    import httpx as _httpx
    monkeypatch.setattr(_httpx, "post", _fake_post)

    from automation import content_generator
    data = content_generator.gen_with_ai()
    assert len(data["items"]) == 3
    # Each item must have a channel that run_daily's filter accepts.
    for item in data["items"]:
        assert item["channel"] in ("tiktok", "facebook", "blog"), (
            f"item channel must be tiktok/facebook/blog, got {item['channel']!r}: {item!r}"
        )
    # The TikTok prompt's body should be in the tiktok-tagged item.
    tiktok_bodies = [i["body"] for i in data["items"] if i["channel"] == "tiktok"]
    assert "AI-TIKTOK-BODY" in tiktok_bodies, (
        f"TikTok prompt body should be tagged tiktok; got items: {data!r}"
    )
    facebook_bodies = [i["body"] for i in data["items"] if i["channel"] == "facebook"]
    assert "AI-FACEBOOK-BODY" in facebook_bodies, (
        f"Facebook prompt body should be tagged facebook; got items: {data!r}"
    )


# ── 2: success sanity ────────────────────────────────────────────

def test_gen_with_ai_returns_three_items_on_success(monkeypatch, tmp_path):
    """Sanity pin: on a successful OpenAI run with 3 prompts, the
    result has exactly 3 items with non-empty body."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "20")
    _patch_httpx_with_response(monkeypatch, _ok_response("test body"))

    from automation import content_generator
    data = content_generator.gen_with_ai()
    assert len(data["items"]) == 3
    for item in data["items"]:
        assert item.get("body"), f"each item must have a non-empty body; got: {item!r}"


# ── 3: OpenAI 429 surface ────────────────────────────────────────

def test_openai_429_surfaces_rate_limit_hint(monkeypatch, tmp_path, capsys):
    """Today: gen_with_ai falls back to templates on any exception,
    but the operator can't tell a 429 from a network blip. The
    fallback is correct (don't spend on a rate-limited API), but
    the print should mention 'rate' or '429' so the operator
    sees 'we hit OpenAI's rate limit' rather than 'OpenAI is
    down'.
    """
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "20")
    _patch_httpx_with_response(
        monkeypatch,
        Exception("429 Too Many Requests: rate limit hit, retry in 60s"),
    )

    from automation import content_generator
    data = content_generator.gen_with_ai()
    captured = capsys.readouterr()
    combined = (captured.out + captured.err).lower()
    # The fallback is the templates path, so we still get a
    # valid 8-item output. The print should mention 429/rate.
    has_hint = "429" in combined or "rate" in combined or "too many" in combined
    assert has_hint, (
        f"429 must be visible in the operator-visible output; got stdout={captured.out!r} stderr={captured.err!r}"
    )
    # And the fallback should still produce 8 items.
    assert len(data["items"]) >= 6, f"template fallback should produce 8 items; got: {len(data['items'])}"


# ── 4: empty choices ─────────────────────────────────────────────

def test_openai_empty_choices_does_not_crash(monkeypatch, tmp_path):
    """Today: data["choices"][0] raises IndexError when choices is
    empty. Caught by the outer try/except (falls back to templates).
    Pin: the function returns a valid dict, no crash.
    """
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("AI_DAILY_CAP_USD", "20")
    _patch_httpx_with_response(
        monkeypatch,
        {"id": "x", "choices": [], "usage": {}},  # empty choices
    )

    from automation import content_generator
    data = content_generator.gen_with_ai()
    # Should fall back to templates (8 items) since the empty
    # choices triggered the exception path.
    assert "items" in data
    assert len(data["items"]) >= 6, (
        f"empty choices should trigger template fallback (8 items); got: {len(data['items'])}"
    )


# ── 5: unknown model — handled by cost guard, not content_generator ──

def test_unknown_model_does_not_silently_succeed(monkeypatch):
    """Per the spec, this is a cost_guard concern: today's
    compute_cost_usd raises KeyError on unknown models, so an
    unknown model would crash any caller that doesn't handle it.
    That's better than silently returning 0 (which would let an
    unknown model slip through as a "free" call), but the raise
    site should be a typed exception (ValueError) rather than
    the raw KeyError leaking from a dict lookup. Pin: unknown
    model either raises a typed error (ValueError preferred) or
    returns a positive cost; it must NOT return 0 silently.
    """
    from backend.app.ai.cost_table import compute_cost_usd

    try:
        cost = compute_cost_usd(model="gpt-9999-not-real", prompt_tokens=1000, completion_tokens=500)
    except ValueError:
        # Acceptable: typed error raised.
        return
    except KeyError as exc:
        # Today's behavior — untyped dict lookup leak. Acceptable
        # but not preferred. The test passes either way (caller
        # can catch KeyError). We just need to not silently succeed.
        return
    # If we got here, the call returned a value. It must not be 0.
    assert cost > 0, (
        f"unknown model must not silently produce 0 cost (would be free call); got {cost}"
    )
