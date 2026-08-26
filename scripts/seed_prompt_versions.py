"""Seed prompt_versions table with v1 templates (idempotent).

Run:  $env:DATABASE_URL="..."; .\venv\Scripts\python.exe scripts\seed_prompt_versions.py
"""
from __future__ import annotations

import asyncio
import os
import sys

ROOT = Path = __import__("pathlib").Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if not os.getenv("DATABASE_URL"):
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())


async def seed() -> tuple[int, int]:
    from sqlalchemy import select

    from backend.app.database import AsyncSessionLocal
    from backend.content_engine_service import PROMPT_TEMPLATES, PROMPT_VERSION
    from backend.models.ml import PromptVersion

    inserted = skipped = 0
    async with AsyncSessionLocal() as db:
        for task_name, template in PROMPT_TEMPLATES.items():
            exists = (
                await db.execute(
                    select(PromptVersion).where(
                        PromptVersion.task_name == task_name,
                        PromptVersion.version == PROMPT_VERSION,
                    )
                )
            ).scalars().first()
            if exists:
                skipped += 1
                continue
            db.add(PromptVersion(task_name=task_name, version=PROMPT_VERSION, template=template))
            inserted += 1
        await db.commit()
    return inserted, skipped


async def _amain() -> None:
    ins, skip = await seed()
    print(f"[seed] inserted={ins} skipped={skip}")


if __name__ == "__main__":
    asyncio.run(_amain())
