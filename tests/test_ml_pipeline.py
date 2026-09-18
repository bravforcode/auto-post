"""ML pipeline: prompt versioning fallback, usage surfacing, token persistence."""
import pytest

from backend.app.config import settings


def test_get_active_prompt_fallback_when_empty():
    import asyncio

    from backend.content_engine_service import PROMPT_TEMPLATES, get_active_prompt

    for task, fallback in PROMPT_TEMPLATES.items():
        assert asyncio.run(get_active_prompt(task, fallback)) == fallback


def test_seed_idempotent():
    import asyncio
    import sys

    from backend.app.database import Base, engine
    from backend.models.ml import PromptVersion  # noqa: F401

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(
                Base.metadata.create_all,
                tables=[Base.metadata.tables["prompt_versions"]],
            )

    asyncio.run(_create())
    sys.path.insert(0, r"C:\auto-post")
    from scripts.seed_prompt_versions import seed

    i1, s1 = __import__("asyncio").run(seed())
    i2, s2 = __import__("asyncio").run(seed())
    assert i1 > 0 and i2 == 0 and (i1 + s1) == (i2 + s2)


def test_generate_full_article_returns_token_fields(monkeypatch):
    """generate_full_article must surface accumulated usage keys."""
    import asyncio

    import backend.content_engine_service as ces

    async def _fake_outline(*a, **kw):
        return (
            {
                "title": "T", "slug": "t", "meta_description": "m",
                "sections": [{"heading": "H1"}, {"heading": "H2"}],
                "schema_type": "Article",
                "lsi_keywords": ["k"],
            },
            {"prompt_tokens": 10, "completion_tokens": 5},
        )

    async def _fake_section(*a, **kw):
        if kw.get("usage_sink") is not None:
            kw["usage_sink"].append({"prompt_tokens": 3, "completion_tokens": 2})
        return "section text"

    monkeypatch.setattr(ces, "generate_article_outline", _fake_outline)
    monkeypatch.setattr(ces, "write_article_section", _fake_section)

    async def _no_affiliate(content, *a, **kw):
        return content

    monkeypatch.setattr(ces, "inject_affiliate_links", _no_affiliate)

    out = asyncio.run(
        ces.generate_full_article("kw", site="site_a", language="en")
    )
    assert out["generation_tokens"] == 25
    assert out["generation_prompt_tokens"] == 16
    assert out["generation_completion_tokens"] == 9


def test_generate_full_article_rejects_partial_section_generation(monkeypatch):
    """A failed section must not become an approvable draft with a hidden marker."""
    import asyncio

    import backend.content_engine_service as ces

    async def _fake_outline(*a, **kw):
        return (
            {
                "title": "T", "slug": "t", "meta_description": "m",
                "sections": [{"heading": "H1"}, {"heading": "H2"}],
                "schema_type": "Article",
                "lsi_keywords": [],
            },
            {},
        )

    async def _fake_section(*a, **kw):
        if kw["heading"] == "H2":
            raise RuntimeError("provider timeout")
        return "section text"

    monkeypatch.setattr(ces, "generate_article_outline", _fake_outline)
    monkeypatch.setattr(ces, "write_article_section", _fake_section)

    with pytest.raises(ces.PartialGenerationError):
        asyncio.run(ces.generate_full_article("kw", site="site_a", language="en"))
