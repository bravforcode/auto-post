"""Embedding cache behaviour (offline — httpx monkeypatched)."""
import pytest

from backend.app.config import settings


@pytest.fixture()
def cache_tables():
    import asyncio

    from backend.app.database import Base, engine
    from backend.models.ml import EmbeddingCache  # noqa: F401 registers table

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(
                Base.metadata.create_all,
                tables=[Base.metadata.tables["embedding_cache"]],
            )

    asyncio.run(_create())
    yield


async def test_cache_hit_skips_second_http_call(monkeypatch, cache_tables):
    import backend.app.services.vector_search as vs

    calls = {"n": 0}

    class _Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"embedding": [0.5] * vs.EMBEDDING_DIMS}]}

    class _Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kw):
            calls["n"] += 1
            return _Resp()

    monkeypatch.setattr(vs.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(settings, "openai_api_key", "test-key", raising=False)

    v1 = await vs.embed_text("cache me")
    assert calls["n"] == 1 and v1 == [0.5] * vs.EMBEDDING_DIMS
    v2 = await vs.embed_text("cache me")
    assert calls["n"] == 1  # second call served from cache
    assert v2 == v1


async def test_no_key_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "", raising=False)
    from backend.app.services.vector_search import embed_text

    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    assert await embed_text('anything') is None


async def test_cache_error_degrades_to_direct_call(monkeypatch, cache_tables):
    """If the cache layer raises, embed must still succeed via direct call."""
    import backend.app.services.vector_search as vs

    calls = {"n": 0}

    class _Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"embedding": [0.1] * vs.EMBEDDING_DIMS}]}

    class _Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kw):
            calls["n"] += 1
            return _Resp()

    async def _boom(*a, **kw):
        raise RuntimeError("cache db down")

    monkeypatch.setattr(vs.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(vs, "_cache_get", _boom)
    monkeypatch.setattr(settings, "openai_api_key", "test-key", raising=False)

    v = await vs.embed_text("degrade path")
    assert calls["n"] == 1 and v == [0.1] * vs.EMBEDDING_DIMS
