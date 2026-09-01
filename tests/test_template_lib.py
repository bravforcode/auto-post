"""Tests for the deterministic template library (Task 2).

Templates must work without any API call. They are the safety net when every
LLM provider is down — the content engine MUST be able to publish from these.
"""
from __future__ import annotations

import pytest


def test_template_script_thai_returns_valid_script():
    from backend.app.ai.template_lib import template_script
    from backend.app.ai.content_types import Script
    s = template_script("AI tools", language="th")
    assert isinstance(s, Script)
    assert s.language == "th"
    assert len(s.body) >= 3
    assert len(s.hashtags) >= 3
    assert s.target_duration_sec > 0


def test_template_script_english_different_from_thai():
    from backend.app.ai.template_lib import template_script
    th = template_script("AI tools", language="th")
    en = template_script("AI tools", language="en")
    assert th.title != en.title  # at minimum, not identical


def test_template_blog_post_thai_has_markdown():
    from backend.app.ai.template_lib import template_blog_post
    p = template_blog_post("AI tools", language="th")
    assert "##" in p.body or "#" in p.body
    assert 500 <= len(p.body) <= 3000


def test_template_social_caption_per_platform():
    from backend.app.ai.template_lib import template_social_caption
    fb = template_social_caption("AI", platform="facebook", language="th")
    ig = template_social_caption("AI", platform="instagram", language="th")
    assert fb.platform == "facebook"
    assert ig.platform == "instagram"
    assert isinstance(fb.hashtags, list)
    # Instagram allows more hashtags than Facebook
    assert len(ig.hashtags) >= 5 or len(fb.hashtags) >= 1


def test_template_script_is_deterministic_same_topic_same_output():
    """Deterministic = same topic, same output, every call. No randomness."""
    from backend.app.ai.template_lib import template_script
    s1 = template_script("AI tools", language="th")
    s2 = template_script("AI tools", language="th")
    assert s1.to_dict() == s2.to_dict()


def test_template_script_different_topics_may_vary():
    """Different topics should NOT be required to differ (hash collisions are
    acceptable), but a deterministic mapping is required."""
    from backend.app.ai.template_lib import template_script
    a = template_script("AI tools", language="en")
    b = template_script("AI tools", language="th")
    c = template_script("stock trading", language="en")
    # Different language for same topic -> at least title differs
    assert a.title != b.title
    # Same language, different topic -> output is still deterministic
    c2 = template_script("stock trading", language="en")
    assert c.to_dict() == c2.to_dict()


def test_template_blog_post_returns_blogpost():
    from backend.app.ai.content_types import BlogPost
    from backend.app.ai.template_lib import template_blog_post
    p = template_blog_post("Cooking with AI", language="en")
    assert isinstance(p, BlogPost)
    assert p.language == "en"
    assert p.target_keyword  # non-empty
    assert p.slug  # non-empty
    assert "##" in p.body or "#" in p.body


def test_template_blog_post_with_target_keyword():
    from backend.app.ai.template_lib import template_blog_post
    p = template_blog_post("Cooking", language="en", target_keyword="meal prep")
    assert p.target_keyword == "meal prep"
    assert "meal prep" in p.body.lower()


def test_template_social_caption_x_platform():
    from backend.app.ai.template_lib import template_social_caption
    cap = template_social_caption("AI", platform="x", language="en")
    assert cap.platform == "x"
    assert isinstance(cap.text, str)
    assert len(cap.text) > 0


def test_template_social_caption_linkedin():
    from backend.app.ai.template_lib import template_social_caption
    cap = template_social_caption("AI", platform="linkedin", language="en")
    assert cap.platform == "linkedin"


def test_template_social_caption_english_minimal():
    """English fallback should produce a caption with at least one hashtag."""
    from backend.app.ai.template_lib import template_social_caption
    cap = template_social_caption("AI", platform="facebook", language="en")
    assert len(cap.hashtags) >= 1


@pytest.mark.parametrize("language", ["th", "en"])
def test_template_script_supports_both_languages(language):
    from backend.app.ai.template_lib import template_script
    s = template_script("topic", language=language)
    assert s.language == language
    assert s.hook  # non-empty
    assert s.cta   # non-empty
    assert s.title
    assert s.description
    assert s.target_duration_sec == 30  # default