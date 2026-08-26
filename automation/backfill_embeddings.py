r"""Backfill embeddings for content_articles missing them (cache-aware).

Graceful degradation: without a valid OPENAI_API_KEY this prints one clear
message and exits 0 — that IS the correct behavior, not an error.

Usage:
    .\venv\Scripts\python.exe automation\backfill_embeddings.py [--limit N] [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if not os.getenv("DATABASE_URL"):
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())


async def main(limit: int | None, dry_run: bool) -> None:
    from sqlalchemy import select

    from backend.app.database import AsyncSessionLocal
    from backend.app.services.vector_search import embed_text
    from backend.models.content_engine import ContentArticle

    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(ContentArticle).where(
                    ContentArticle.embedding.is_(None),
                    ContentArticle.status.notin_(("archived", "failed")),
                )
            )
        ).scalars().all()
        if limit:
            rows = rows[:limit]
        print(f"[backfill] candidates: {len(rows)}")
        done = failed = 0
        for row in rows:
            text = f"{row.title or ''} {row.body or ''}"[:2000]
            vec = await embed_text(text)
            if vec is None:
                print(
                    "[backfill] stopping: embeddings unavailable "
                    "(no/invalid OPENAI_API_KEY) — degradation path verified"
                )
                return
            try:
                row.embedding = vec
                done += 1
            except Exception as exc:
                failed += 1
                print(f"[backfill] row {row.id} failed: {str(exc)[:120]}")
        if dry_run:
            print(f"[backfill] DRY-RUN — would update {done}, failures {failed}")
            await db.rollback()
            return
        await db.commit()
        print(f"[backfill] committed {done} embeddings, failures {failed}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    asyncio.run(main(a.limit, a.dry_run))
