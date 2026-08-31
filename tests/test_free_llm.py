"""Test free LLM client — template fallback when no providers available."""
import os
import sys
from pathlib import Path

# Bootstrap path
_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

# Ensure no real provider keys
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("GEMINI_API_KEY", None)
os.environ["LLM_PROVIDER"] = "auto"

from backend.app.ai.free_llm import (  # noqa: E402
    generate_text,
    generate_video_script,
    try_generate_text,
)


def test_try_generate_text_returns_none_when_no_providers():
    """No keys = no provider can respond = None returned (not raise)."""
    out = try_generate_text("hello", max_tokens=10)
    assert out is None


def test_generate_text_raises_when_no_providers():
    """generate_text (not try_) raises RuntimeError when no provider works."""
    try:
        generate_text("hello", max_tokens=10)
        raise AssertionError("expected RuntimeError")
    except RuntimeError as e:
        assert "no llm provider" in str(e).lower()


def test_video_script_falls_back_to_template():
    """When LLM unavailable, returns template (not raise)."""
    out = generate_video_script("test topic", niche="tech", language="th")
    assert isinstance(out, dict)
    assert "hook" in out
    assert "body" in out
    assert "cta" in out
    assert "title" in out
    assert isinstance(out["hashtags"], list)
    assert len(out["hashtags"]) >= 3


def test_video_script_english_template():
    """English language = English template."""
    out = generate_video_script("test topic", niche="tech", language="en")
    assert "30 seconds" in out["description"] or "follow" in out["cta"].lower()


def test_explicit_provider_groq():
    """Provider=groq + no key = None (not raise)."""
    out = try_generate_text("x", max_tokens=10, provider="groq")
    assert out is None
