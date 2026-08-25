"""Phase 4 proof: LIVE pgvector cosine dedup via find_duplicate_id (SQL `<=>` path).

EMBED STUB NOTE: backend.app.services.vector_search.find_duplicate_id(keyword,
site, vector) takes the vector as an argument and NEVER calls embed_text
(embed_text is only used by is_duplicate_article). Because OPENAI_API_KEY in
this environment is INVALID, we still monkeypatch vs.embed_text with a
deterministic async stub returning the SAME list used for insertion — so any
accidental embedding path is neutralized and ONLY the SQL cosine_distance
path is under test.
"""
import os

# MUST be set BEFORE importing backend modules (database engine binds URL).
os.environ["DATABASE_URL"] = "postgresql+asyncpg://auto_post:auto_post@localhost:5432/auto_post"
os.environ.setdefault("DUPLICATE_COSINE_DISTANCE", "0.2")

import asyncio  # noqa: E402
import sys  # noqa: E402
import uuid  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root

from sqlalchemy import text  # noqa: E402

DIMS = 1536


def pgvector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:g}" for x in vec) + "]"


async def main() -> None:
    from backend.app.database import AsyncSessionLocal, engine
    import backend.app.services.vector_search as vs

    # ---- STUB embedding path (invalid OpenAI key in env) -------------------
    base = [0.1] * DIMS

    async def _stub_embed_text(_text: str) -> list[float] | None:
        return base  # same vector family used for insertion

    vs.embed_text = _stub_embed_text

    v_close = list(base)
    v_close[0] += 0.01  # cos distance ~1e-5 << 0.2 -> duplicate of base
    v_far = [0.001] * DIMS
    v_far[0] = 0.9
    v_far[5] = 1.0  # cos distance ~0.93 > 0.2 -> NOT a duplicate

    ids: dict[str, str] = {}
    try:
        async with AsyncSessionLocal() as session:
            # idempotent pre-clean
            await session.execute(
                text("DELETE FROM content_articles WHERE title LIKE 'dedup-proof-%'")
            )
            await session.commit()

            for title, vec in (
                ("dedup-proof-a", base),
                ("dedup-proof-b", v_close),
                ("dedup-proof-c", v_far),
            ):
                aid = str(uuid.uuid4())  # id has no DB server-default
                res = await session.execute(
                    text(
                        "INSERT INTO content_articles "
                        "(id, site, slug, title, body, status, language, content_type, "
                        " views_total, views_30d, unique_visitors, search_impressions_30d, "
                        " search_clicks_30d, affiliate_clicks, affiliate_revenue, needs_refresh) "
                        "VALUES (:id, 'site_a', :slug, :title, 'proof body', 'draft', 'en', 'article', "
                        " 0, 0, 0, 0, 0, 0, 0.00, false) "
                        "RETURNING id"
                    ),
                    {"id": aid, "slug": title, "title": title},
                )
                aid = res.scalar_one()
                ids[title] = aid
                await session.execute(
                    text(
                        "UPDATE content_articles SET embedding = CAST(:vec AS vector) "
                        "WHERE id = :id"
                    ),
                    {"vec": pgvector_literal(vec), "id": aid},
                )
                await session.commit()

        # ---- PROOF: query with SECOND article's args -----------------------
        # exclude_id=b proves self-exclusion: querying with b's own identity
        # must still surface a (the true nearest neighbour), never b itself.
        dup_b = await vs.find_duplicate_id(
            "dedup-proof-b", "site_a", v_close, exclude_id=ids["dedup-proof-b"]
        )
        if dup_b == ids["dedup-proof-a"]:
            print(f"PROOF_OK duplicate={dup_b}")
        else:
            print(
                f"PROOF_FAIL expected={ids['dedup-proof-a']} got={dup_b} "
                f"(a={ids['dedup-proof-a']} b={ids['dedup-proof-b']})"
            )

        # ---- NEGATIVE CONTROL: orthogonal-ish third article -----------------
        dup_c = await vs.find_duplicate_id("dedup-proof-c", "site_a", v_far)
        if dup_c is None or dup_c not in (ids["dedup-proof-a"], ids["dedup-proof-b"]):
            print(f"CONTROL_OK result={dup_c}")
        else:
            print(f"CONTROL_FAIL got={dup_c}")
    finally:
        # ---- CLEANUP: restore pristine DB ----------------------------------
        async with AsyncSessionLocal() as session:
            await session.execute(
                text("DELETE FROM content_articles WHERE title LIKE 'dedup-proof-%'")
            )
            await session.commit()
            remaining = (
                await session.execute(
                    text("SELECT count(*) FROM content_articles WHERE title LIKE 'dedup-proof-%'")
                )
            ).scalar_one()
        await engine.dispose()
        if remaining == 0:
            print("CLEANUP_OK")
        else:
            print(f"CLEANUP_FAIL remaining={remaining}")


if __name__ == "__main__":
    asyncio.run(main())
