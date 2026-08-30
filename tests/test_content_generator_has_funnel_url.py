"""Tests for content_generator wiring — Task 9 of monetization v1 plan.

Verifies gen_templated() output contains:
- Funnel URL (at least 1 item)
- /go/test-slug reference (at least 1 item)
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def test_templated_output_includes_funnel_url():
    from automation.content_generator import gen_templated
    data = gen_templated()
    fb_items = [i for i in data["items"] if i["channel"] == "facebook"]
    assert len(fb_items) > 0
    combined = " ".join(i["body"] for i in fb_items)
    assert "graxia-os-funnel.vercel.app" in combined, (
        "No FB post mentions the funnel URL. Content links to dead paths."
    )


def test_templated_output_references_test_slug():
    from automation.content_generator import gen_templated
    data = gen_templated()
    found = any("/go/test-slug" in i["body"] for i in data["items"])
    assert found, "No item references /go/test-slug — affiliate link not wired"


def test_templated_output_has_both_funnel_and_affiliate_across_items():
    """At least one item should have funnel URL, at least one should have /go/ slug."""
    from automation.content_generator import gen_templated
    data = gen_templated()
    has_funnel = any("graxia-os-funnel.vercel.app" in i["body"] for i in data["items"])
    has_affiliate = any("/go/test-slug" in i["body"] for i in data["items"])
    assert has_funnel, "No item references funnel URL"
    assert has_affiliate, "No item references /go/test-slug"