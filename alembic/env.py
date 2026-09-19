"""Alembic environment — async engine, DATABASE_URL env overrides ini value.

Metadata-driven: importing every model module registers tables on Base so
revisions can create/drop straight from metadata (no hand-transcribed schema,
zero drift risk against models).
"""
import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config

from backend.app.database import Base

# register ALL model modules so Base.metadata is complete
import backend.models.user  # noqa: F401
import backend.models.opportunity  # noqa: F401
import backend.models.content_engine  # noqa: F401
import backend.models.ml  # noqa: F401
import backend.models.social  # noqa: F401
import backend.models.video_analysis  # noqa: F401
import backend.models.video_analysis_run  # noqa: F401
import backend.models.publish_attempt  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# content_drafts has FKs to contacts/submissions which were never extracted —
# it must never be created by migrations in this repo.
_EXCLUDED_TABLES = {"content_drafts"}


def _url() -> str:
    """Honor DATABASE_URL_FILE for the production one-shot migrate container."""
    direct = os.getenv("DATABASE_URL", "").strip()
    if direct:
        return direct
    secret_path = os.getenv("DATABASE_URL_FILE", "").strip()
    if secret_path:
        try:
            with open(secret_path, encoding="utf-8") as handle:
                value = handle.read().strip()
            if value:
                return value
        except OSError:
            pass
    return config.get_main_option("sqlalchemy.url")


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
    """Build the async engine, force search_path to public, and run
    the migrations on a sync connection.

    Why we override search_path: production runs against the public
    schema (the project's main DB). For tests that need isolated
    schemas, the test fixture should set `ALTER ROLE ... IN DATABASE
    ... SET search_path` BEFORE calling alembic, so the DSN picks it
    up automatically. For the dev path we pin to public so the
    DDL lands in the right place without an .env tweak.
    """
    url = _url()
    # SQLAlchemy's async URL doesn't carry server_settings via
    # asyncpg, so we pass them through the engine's connect_args.
    # Production URLs already point at the right DB; this is a
    # no-op when the DSN is well-formed.
    engine_kwargs: dict = {"poolclass": pool.NullPool}
    if "asyncpg" in url:
        # Read search_path override from env (default 'public').
        schema = os.getenv("ALEMBIC_SCHEMA", "public")
        engine_kwargs["connect_args"] = {"server_settings": {"search_path": schema}}
    connectable = async_engine_from_config(
        {"sqlalchemy.url": url}, prefix="sqlalchemy.", **engine_kwargs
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
