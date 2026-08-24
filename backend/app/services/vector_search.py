"""Semantic duplicate check — contract: `await is_duplicate_article(keyword, site) -> bool`
(content_engine_tasks.py:62-63; ImportError-tolerant caller).
Standalone build has no pgvector query path wired → always False (no dedup),
logged once. Real impl requires Postgres+pgvector embedding backfill.
"""
import logging

logger = logging.getLogger(__name__)
_warned = False


async def is_duplicate_article(keyword: str, site: str) -> bool:
    global _warned
    if not _warned:
        _warned = True
        logger.info(
            "vector_search: semantic dedup DISABLED in standalone build "
            "(no embedding index); is_duplicate_article always returns False"
        )
    return False
