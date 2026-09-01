"""Test content generator (LLM with template fallback)."""
def test_generate_script_uses_llm_when_available():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import Script
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: '{"hook":"h","body":["b1","b2"],"cta":"c","title":"t","description":"d","hashtags":["#a"]}'
    s = gen.generate_script(topic="AI", platform="tiktok", language="th")
    assert isinstance(s, Script)
    assert s.hook == "h"

def test_generate_script_falls_back_to_template_on_llm_failure():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import Script
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: None
    s = gen.generate_script(topic="AI", platform="tiktok", language="th")
    assert isinstance(s, Script)
    assert s.language == "th"
    assert s.hook != "h"  # template, not LLM marker

def test_generate_script_handles_malformed_json():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import Script
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: "not json"
    s = gen.generate_script(topic="AI", platform="tiktok", language="th")
    assert isinstance(s, Script)

def test_generate_script_handles_markdown_fenced_json():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import Script
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: '```json\n{"hook":"h","body":["b"],"cta":"c","title":"t","description":"d","hashtags":["#a"]}\n```'
    s = gen.generate_script(topic="AI", platform="tiktok", language="th")
    assert s.hook == "h"

def test_generate_blog_en():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import BlogPost
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: '{"title":"t","body":"## body","meta_description":"d","slug":"s","target_keyword":"k","secondary_keywords":[],"language":"en","word_count":100}'
    p = gen.generate_blog(topic="X", language="en")
    assert isinstance(p, BlogPost)
    assert p.language == "en"

def test_generate_blog_falls_back_on_failure():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import BlogPost
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: None
    p = gen.generate_blog(topic="X", language="en")
    assert isinstance(p, BlogPost)
    assert p.word_count > 50

def test_generate_caption_facebook():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import SocialCaption
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: '{"text":"hi","hashtags":["#a"],"language":"th","platform":"facebook","media_url":null,"cta_url":null}'
    c = gen.generate_caption(topic="X", platform="facebook", language="th")
    assert c.platform == "facebook"

def test_generate_caption_falls_back_on_malformed():
    from backend.app.ai.generator import ContentGenerator
    from backend.app.ai.content_types import SocialCaption
    gen = ContentGenerator()
    gen.llm.generate = lambda *a, **k: "{ broken json"
    c = gen.generate_caption(topic="X", platform="instagram", language="th")
    assert isinstance(c, SocialCaption)
    assert c.platform == "instagram"
    assert len(c.hashtags) >= 1  # template has hashtags
