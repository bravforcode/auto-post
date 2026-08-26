"""Semantic duplicate detection — REAL pgvector implementation.

Path: keyword -> OpenAI text-embedding-3-small (1536-d, matches Vector(1536))
      -> SQL cosine distance `<=>` against content_articles.embedding
      -> duplicate if any same-site article within DUPLICATE_COSINE_DISTANCE.

Degraded modes (return False = "not a duplicate", never blocks pipeline):
- non-PostgreSQL engine (sqlite dev): Vector column is JSON there; <=> unsupported.
- no OPENAI_API_KEY: cannot embed the query.
Both log once. Caller (content_engine_tasks.py:62-73) also tolerates absence.

Verification without an OpenAI key: tests inject embeddings directly and call
`find_duplicate_id` (the SQL path) — proving the vector query itself.
"""
import hashlib
import logging
import os

import httpx
from sqlalchemy import select

from backend.app.config import settings
from backend.app.database import AsyncSessionLocal, engine

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMS = 1536
_warned: dict[str, bool] = {}


def _warn_once(key: str, msg: str) -> None:
    if not _warned.get(key):
        _warned[key] = True
        logger.warning("%s", msg)


def _cache_key(text: str) -> str:
    """sha256 over exactly what gets embedded: model|dims|text[:8000]."""
    payload = f"{EMBEDDING_MODEL}|{EMBEDDING_DIMS}|{text[:8000]}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def _cache_get(text_hash: str) -> list[float] | None:
    """Cached embedding if present and well-formed; None on miss/corrupt row."""
    from backend.models.ml import EmbeddingCache

    async with AsyncSessionLocal() as session:
        row = (
            await session.execute(
                select(EmbeddingCache).where(EmbeddingCache.text_hash == text_hash)
            )
        ).scalar_one_or_none()
    if row is None or row.embedding is None:
        return None
    vec = list(row.embedding)
    if len(vec) != EMBEDDING_DIMS or not all(isinstance(x, (int, float)) for x in vec):
        logger.warning("embedding_cache: corrupt row %s… ignored — re-embedding", text_hash[:12])
        return None
    return vec


async def _cache_put(text_hash: str, vector: list[float]) -> None:
    """Insert-or-repair one cache row (unique key → update, never a 2nd insert)."""
    from backend.models.ml import EmbeddingCache

    async with AsyncSessionLocal() as session:
        row = (
            await session.execute(
                select(EmbeddingCache).where(EmbeddingCache.text_hash == text_hash)
            )
        ).scalar_one_or_none()
        if row is None:
            session.add(
                EmbeddingCache(
                    text_hash=text_hash,
                    model=EMBEDDING_MODEL,
                    dims=EMBEDDING_DIMS,
                    embedding=vector,
                )
            )
        else:  # e.g. repairing a corrupt row under the same hash
            row.embedding = vector
            row.model = EMBEDDING_MODEL
            row.dims = EMBEDDING_DIMS
        await session.commit()


async def embed_text(text: str) -> list[float] | None:
    """Embed via OpenAI; None when unavailable (degraded).

    Cache-first: sha256(model|dims|text[:8000]) is looked up in the
    embedding_cache table BEFORE calling the API; successful responses are
    stored back. Any cache error logs a warning and falls through to the
    direct API call — caching must never break embedding.
    """
    key = settings.openai_api_key or os.getenv("OPENAI_API_KEY", "")
    if not key:
        _warn_once("nokey", "vector_search: no OPENAI_API_KEY — semantic dedup disabled")
        return None
    text_hash = _cache_key(text)
    try:
        cached = await _cache_get(text_hash)
        if cached is not None:
            return cached
    except Exception as exc:
        logger.warning("embedding_cache: lookup failed (%s) — direct call", exc)
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": EMBEDDING_MODEL, "input": text[:8000], "dimensions": EMBEDDING_DIMS},
        )
    r.raise_for_status()
    vector = r.json()["data"][0]["embedding"]
    try:
        await _cache_put(text_hash, vector)
    except Exception as exc:
        logger.warning("embedding_cache: store failed (%s)", exc)
    return vector


async def find_duplicate_id(
    keyword: str,
    site: str,
    vector: list[float],
    exclude_id: str | None = None,
) -> str | None:
    """SQL path: nearest neighbour by cosine distance on pgvector.

    exclude_id: id of the article the caller IS (e.g. re-checking an existing
    row) — excluded from the match so an article can never be flagged as its
    own duplicate. Ordering is pinned to (cosine_distance asc, id asc) so
    limit(1) tie-breaking is deterministic.
    """
    if engine.dialect.name != "postgresql":
        _warn_once(
            "sqlite",
            "vector_search: non-PostgreSQL engine — <=> cosine query unavailable, dedup disabled",
        )
        return None
    from backend.models.content_engine import ContentArticle

    threshold = float(os.getenv("DUPLICATE_COSINE_DISTANCE", "0.2"))
    conditions = [
        ContentArticle.site == site,
        ContentArticle.status.notin_(("archived", "failed")),
        ContentArticle.embedding.isnot(None),
        ContentArticle.embedding.cosine_distance(vector) < threshold,
    ]
    if exclude_id:
        conditions.append(ContentArticle.id != exclude_id)
    async with AsyncSessionLocal() as session:
        stmt = (
            select(ContentArticle.id)
            .where(*conditions)
            .order_by(ContentArticle.embedding.cosine_distance(vector), ContentArticle.id)
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()


async def is_duplicate_article(keyword: str, site: str) -> bool:
    vector = await embed_text(keyword)
    if vector is None:
        return False
    dup = await find_duplicate_id(keyword, site, vector)
    if dup is not None:
        logger.info("vector_search: '%s'@%s duplicates article %s", keyword, site, dup)
    return dup is not None
