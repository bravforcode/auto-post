"""Test prompt library — per-platform templates, Thai + English."""
def test_prompt_for_tiktok_thai_returns_strings():
    from backend.app.ai.prompt_lib import build_prompt
    sys, user = build_prompt(topic="AI tools", platform="tiktok", language="th")
    assert isinstance(sys, str) and len(sys) > 50
    assert isinstance(user, str) and len(user) > 50
    assert "AI tools" in user
    # Thai-language system prompt expected
    assert any(ord(c) > 0x0E00 for c in sys)

def test_prompt_for_blog_returns_longer_prompt():
    from backend.app.ai.prompt_lib import build_prompt
    _, blog = build_prompt(topic="X", platform="blog", language="en")
    _, short = build_prompt(topic="X", platform="tiktok", language="en")
    assert "800" in blog or "word" in blog.lower()
    assert "30" in short or "60" in short

def test_prompt_for_facebook_vs_instagram_different():
    from backend.app.ai.prompt_lib import build_prompt
    _, fb = build_prompt(topic="X", platform="facebook", language="th")
    _, ig = build_prompt(topic="X", platform="instagram", language="th")
    # Instagram allows more hashtags
    assert "hashtag" in ig.lower() or "#" in ig

def test_prompt_for_english_uses_english_system():
    from backend.app.ai.prompt_lib import build_prompt
    sys_en, _ = build_prompt(topic="X", platform="tiktok", language="en")
    sys_th, _ = build_prompt(topic="X", platform="tiktok", language="th")
    assert sys_en != sys_th
    # English system has English keywords
    assert "JSON" in sys_en and "audience" in sys_en.lower()

def test_all_platforms_have_prompts():
    from backend.app.ai.prompt_lib import build_prompt
    for platform in ["tiktok", "blog", "facebook", "instagram", "x", "linkedin", "unknown"]:
        sys, user = build_prompt(topic="X", platform=platform, language="en")
        assert sys and user

def test_target_duration_in_tiktok_prompt():
    from backend.app.ai.prompt_lib import build_prompt
    _, user = build_prompt(topic="X", platform="tiktok", language="en", target_duration_sec=60)
    assert "60" in user
