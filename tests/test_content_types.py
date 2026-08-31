"""Tests for content type definitions (Task 1)."""


def test_script_has_required_fields():
    from backend.app.ai.content_types import Script

    s = Script(
        hook="test hook",
        body=["line 1", "line 2"],
        cta="click here",
        title="title",
        description="desc",
        hashtags=["#a", "#b"],
        language="th",
        target_duration_sec=30,
    )
    assert s.hook == "test hook"
    assert len(s.body) == 2
    assert s.target_duration_sec == 30


def test_script_to_json_roundtrip():
    import json

    from backend.app.ai.content_types import Script

    s = Script(
        hook="h",
        body=["b"],
        cta="c",
        title="t",
        description="d",
        hashtags=["#a"],
        language="th",
        target_duration_sec=15,
    )
    s2 = Script.from_json(json.dumps(s.to_dict()))
    assert s2 == s


def test_blogpost_has_required_fields():
    from backend.app.ai.content_types import BlogPost

    bp = BlogPost(
        title="T",
        body="B",
        meta_description="desc",
        slug="s",
        target_keyword="kw",
    )
    assert bp.title == "T"
    assert bp.language == "th"
    assert bp.secondary_keywords == []
    assert bp.to_dict()["slug"] == "s"


def test_social_caption_has_required_fields():
    from backend.app.ai.content_types import SocialCaption

    sc = SocialCaption(
        text="hello",
        hashtags=["#x"],
        media_url=None,
        cta_url=None,
    )
    assert sc.platform == "facebook"
    assert sc.language == "th"
    assert sc.to_dict()["text"] == "hello"


def test_video_scene_has_required_fields():
    from backend.app.ai.content_types import VideoScene

    vs = VideoScene(
        visual_query="cat",
        text_overlay="แมว",
        duration_sec=10,
        voiceover_text="meow",
    )
    assert vs.visual_query == "cat"
    assert vs.duration_sec == 10


def test_video_scene_to_dict():
    from backend.app.ai.content_types import VideoScene

    vs = VideoScene(
        visual_query="cat",
        text_overlay="แมว",
        duration_sec=10,
        voiceover_text="meow",
    )
    d = vs.to_dict()
    assert d["visual_query"] == "cat"
    assert d["text_overlay"] == "แมว"
    assert d["duration_sec"] == 10
    assert d["voiceover_text"] == "meow"


def test_ai_package_exports_types():
    from backend.app.ai import BlogPost, Script, SocialCaption, VideoScene

    assert Script is not None
    assert BlogPost is not None
    assert SocialCaption is not None
    assert VideoScene is not None