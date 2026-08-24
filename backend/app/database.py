"""
Async database layer — spec §1 "backend/app/database.py — AsyncSessionLocal, get_db".

Base lives HERE (spec §2.2: "แก้ import เป็น from backend.app.database import Base").
Engine URL from DATABASE_URL; defaults to local SQLite (dev, $0) — Postgres/Supabase
via env for prod. SQLite gets JSON-typed variants for JSONB/Vector columns
(see backend/models/content_engine.py with_variant usage).
"""
import os
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared declarative base for ALL standalone models."""


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    return url or "sqlite+aiosqlite:///./auto_post.db"


DATABASE_URL = _database_url()

engine = create_async_engine(DATABASE_URL, echo=False, future=True)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an AsyncSession (contract: api/content_engine.py:44)."""
    async with AsyncSessionLocal() as session:
        yield session
