"""Reproduce schedule 500 on PG: write tz-aware datetime into content_articles.scheduled_at."""
import asyncio
import os
import sys
from datetime import UTC, datetime

sys.path.insert(0, r"C:\auto-post")
os.environ["DATABASE_URL"] = "postgresql+asyncpg://auto_post:auto_post@localhost:5433/auto_post"

from backend.app.database import AsyncSessionLocal  # noqa: E402
from backend.models.content_engine import ContentArticle  # noqa: E402
from sqlalchemy import select  # noqa: E402


async def main() -> None:
    aid = open("scripts/e2e_art.txt").read().strip()
    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(ContentArticle).where(ContentArticle.id == aid))).scalar_one()
        print("BEFORE:", row.scheduled_at)
        row.scheduled_at = datetime.now(UTC).replace(microsecond=0)
        try:
            await db.commit()
            print("AWARE_WRITE_OK ->", row.scheduled_at)
        except Exception as exc:
            print("AWARE_WRITE_FAIL:", type(exc).__name__, str(exc)[:300])
            await db.rollback()
            row.scheduled_at = datetime.now(UTC).replace(microsecond=0, tzinfo=None)
            try:
                await db.commit()
                print("NAIVE_WRITE_OK ->", row.scheduled_at)
            except Exception as exc2:
                print("NAIVE_WRITE_FAIL:", type(exc2).__name__, str(exc2)[:300])


asyncio.run(main())
