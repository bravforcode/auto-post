"""Alembic environment — async engine, DATABASE_URL env overrides ini value.

Metadata-driven: importing every model module registers tables on Base so
revisions can create/drop straight from metadata (no hand-transcribed schema,
zero drift risk against models).
"""
import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from backend.app.database import Base

# register ALL model modules so Base.metadata is complete
import backend.models.user  # noqa: F401
import backend.models.opportunity  # noqa: F401
import backend.models.content_engine  # noqa: F401
import backend.models.ml  # noqa: F401
import backend.models.social  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# content_drafts has FKs to contacts/submissions which were never extracted —
# it must never be created by migrations in this repo.
_EXCLUDED_TABLES = {"content_drafts"}


def _url() -> str:
    return os.getenv("DATABASE_URL", "").strip() or config.get_main_option("sqlalchemy.url")


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=lambda obj, name, type_, reflected, attrs: name not in _EXCLUDED_TABLES,
        compare_type=False,
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_async_migrations() -> None:
    connectable = async_engine_from_config(
        {"sqlalchemy.url": _url()}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    async with connectable.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(_run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
