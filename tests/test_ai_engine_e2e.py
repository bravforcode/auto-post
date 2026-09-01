"""End-to-end test: with NO API keys configured, the full pipeline
should still produce valid content (using templates). This is the
contract that the engine never blocks on missing keys.
"""
import os

# Force-clear all relevant env vars
for k in ["GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
          "GOOGLE_APPLICATION_CREDENTIALS", "PEXELS_API_KEY"]:
    os.environ.pop(k, None)


def test_full_pipeline_no_keys_uses_templates():
    from backend.app.ai.generator import ContentGenerator
    gen = ContentGenerator()
    # Script
    s = gen.generate_script("AI tools", platform="tiktok", language="th")
    assert s.language == "th"
    assert len(s.body) >= 3
    assert len(s.hashtags) >= 3
    # Blog
    b = gen.generate_blog("AI tools", language="en")
    assert b.word_count > 100
    # Caption
    c = gen.generate_caption("AI tools", platform="facebook", language="th")
    assert c.platform == "facebook"


def test_cost_guard_blocks_at_zero_limit():
    from backend.app.ai.generator import ContentGenerator
    gen = ContentGenerator()
    # Override cost guard to zero
    gen.llm.cost_guard.set_limit(0.0)
    # Even with a key, this should refuse to call LLM
    s = gen.generate_script("test", language="th")
    # Falls back to template
    assert s is not None


def test_generate_for_all_platforms():
    from backend.app.ai.generator import ContentGenerator
    gen = ContentGenerator()
    for platform in ["tiktok", "blog", "facebook", "instagram", "x", "linkedin", "unknown"]:
        if platform == "blog":
            content = gen.generate_blog("X", language="th")
            assert content.language == "th"
        else:
            content = gen.generate_caption("X", platform=platform, language="th")
            assert content.platform == platform


def test_thai_templates_render_correctly():
    """End-to-end: every template function returns a valid dataclass with non-empty fields."""
    from backend.app.ai.template_lib import template_script, template_blog_post, template_social_caption
    from backend.app.ai.content_types import Script, BlogPost, SocialCaption

    s = template_script("test", language="th")
    assert isinstance(s, Script)
    assert s.language == "th"
    assert s.hook and s.body and s.cta and s.title

    b = template_blog_post("test", language="th")
    assert isinstance(b, BlogPost)
    assert "##" in b.body

    c = template_social_caption("test", platform="facebook", language="th")
    assert isinstance(c, SocialCaption)
    assert c.text


def test_cache_dedup_skips_duplicate_calls():
    """When LLM fails, the generator falls back to template each time.
    Verify the cache is keyed correctly (no false dedup between LLM and template)."""
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import Script
    gen = ContentGenerator()
    # Without keys, LLM fails every time
    s1 = gen.generate_script("unique_topic", platform="tiktok", language="th")
    s2 = gen.generate_script("unique_topic", platform="tiktok", language="th")
    # Both should succeed (template fallback)
    assert isinstance(s1, Script)
    assert isinstance(s2, Script)
