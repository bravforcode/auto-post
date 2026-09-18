"""
Async database layer — spec §1 "backend/app/database.py — AsyncSessionLocal, get_db".

Base lives HERE (spec §2.2: "แก้ import เป็น from backend.app.database import Base").
Engine URL from DATABASE_URL; defaults to local SQLite (dev, $0) — Postgres/Supabase
via env for prod. SQLite gets JSON-typed variants for JSONB/Vector columns
(see backend/models/content_engine.py with_variant usage).
"""
import os
from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy.engine import make_url

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared declarative base for ALL standalone models."""


def validate_database_startup(
    *,
    environment: str | None = None,
    database_url: str | None = None,
    database_url_file: str | None = None,
) -> str:
    """Resolve and validate the database DSN before creating the engine.

    Development retains the documented SQLite fallback. Staging and
    production require a non-empty, readable DSN from ``DATABASE_URL`` or
    ``DATABASE_URL_FILE`` and only accept an async PostgreSQL driver URL.
    Error messages never include the DSN or file contents.
    """
    raw_environment = os.getenv("ENV", "development") if environment is None else environment
    normalized_environment = str(raw_environment).strip().lower()
    if normalized_environment not in {"development", "staging", "production"}:
        raise RuntimeError("ENV must be one of: development, staging, production")

    raw_url = os.getenv("DATABASE_URL", "") if database_url is None else database_url
    url = str(raw_url or "").strip()
    file_path_value = os.getenv("DATABASE_URL_FILE", "") if database_url_file is None else database_url_file
    file_path = str(file_path_value or "").strip()
    file_url = ""
    if file_path:
        try:
            file_url = Path(file_path).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            raise RuntimeError("DATABASE_URL_FILE is unreadable") from None
        if not file_url:
            raise RuntimeError("DATABASE_URL_FILE is empty")
        try:
            parsed_file = make_url(file_url)
        except Exception:
            raise RuntimeError("DATABASE_URL_FILE must contain a valid database DSN") from None
        if not parsed_file.drivername or "://" not in file_url:
            raise RuntimeError("DATABASE_URL_FILE must contain a valid database DSN")

    selected_url = url or file_url

    if normalized_environment in {"staging", "production"}:
        if not selected_url:
            raise RuntimeError("DATABASE_URL or DATABASE_URL_FILE is required outside development")
        values_to_validate = [value for value in (url, file_url) if value]
        for value in values_to_validate:
            try:
                parsed = make_url(value)
            except Exception:
                raise RuntimeError(
                    "staging/production DATABASE_URL must be a valid PostgreSQL DSN"
                ) from None
            if parsed.drivername != "postgresql+asyncpg":
                raise RuntimeError(
                    "staging/production DATABASE_URL must use an approved async PostgreSQL DSN"
                )
            if not parsed.host or not parsed.database:
                raise RuntimeError(
                    "staging/production DATABASE_URL must include PostgreSQL host and database"
                )
        return selected_url
    return selected_url or "sqlite+aiosqlite:///./auto_post.db"


def _database_url() -> str:
    """Resolve a DSN and fail closed before module-level engine creation."""
    return validate_database_startup()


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
