"""Verify the complete Alembic schema on an explicit PostgreSQL database.

This command is intentionally non-destructive: it upgrades the selected
database to head and inspects the resulting schema, but it never downgrades or
deletes tables. Use a disposable PostgreSQL database for a clean verification;
the production migrate service remains the deployment authority.

The connection string is read from ``DATABASE_URL`` and is never printed.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "users",
    "opportunities",
    "content_keywords",
    "content_articles",
    "affiliate_programs",
    "affiliate_clicks",
    "revenue_snapshots",
    "social_posts",
    "reels_queue",
    "approval_audit_log",
    "pilot_uploads",
    "video_analysis_jobs",
    "video_analysis_runs",
    "publish_attempts",
    "funnel_events",
    "processed_stripe_events",
    "embedding_cache",
    "prompt_versions",
    "alembic_version",
}
REQUIRED_COLUMNS = {
    "reels_queue": {"tiktok_publish_id", "youtube_video_id", "analysis_job_id"},
    "social_posts": {"analysis_job_id", "analysis_result_hash"},
    "video_analysis_jobs": {
        "idempotency_key",
        "active_run_id",
        "lease_token",
        "lease_expires_at",
        "input_sha256",
        "analysis_result_hash",
        "analysis_review_status",
    },
    "video_analysis_runs": {"run_id", "lease_token", "result_sha256"},
    "publish_attempts": {"idempotency_key", "status", "external_id", "lease_expires_at"},
}
REQUIRED_INDEXES = {
    "publish_attempts": {"ux_publish_attempts_provider_external_id"},
    "video_analysis_jobs": {
        "ux_video_analysis_jobs_tenant_idempotency",
        "ux_video_analysis_jobs_single_idempotency",
    },
}


def _database_url() -> str:
    value = os.getenv("DATABASE_URL", "").strip()
    if not value:
        raise SystemExit("DATABASE_URL is required; no database was inspected")
    if not value.startswith("postgresql+asyncpg://"):
        raise SystemExit("verify_migrations.py requires a PostgreSQL asyncpg DATABASE_URL")
    return value


def _run_upgrade(env: dict[str, str]) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode:
        # Alembic diagnostics can include a DSN or provider response. Keep the
        # operator-facing output generic and let the service logs hold details.
        raise SystemExit(f"MIGRATION_FAILED exit_code={result.returncode}")


async def _inspect_schema(url: str) -> tuple[set[str], dict[str, set[str]], dict[str, set[str]], str | None]:
    engine = create_async_engine(url, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            def read(sync_connection):
                inspector = inspect(sync_connection)
                tables = set(inspector.get_table_names())
                columns = {
                    table: {item["name"] for item in inspector.get_columns(table)}
                    for table in REQUIRED_COLUMNS
                    if table in tables
                }
                indexes = {
                    table: {item["name"] for item in inspector.get_indexes(table)}
                    for table in REQUIRED_INDEXES
                    if table in tables
                }
                version = (
                    sync_connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
                    if "alembic_version" in tables
                    else None
                )
                return tables, columns, indexes, version

            return await connection.run_sync(read)
    finally:
        await engine.dispose()


def main() -> int:
    url = _database_url()
    environment = os.environ.copy()
    environment["DATABASE_URL"] = url
    _run_upgrade(environment)
    tables, columns, indexes, version = asyncio.run(_inspect_schema(url))
    missing_tables = sorted(EXPECTED_TABLES - tables)
    missing_columns = {
        table: sorted(required - columns.get(table, set()))
        for table, required in REQUIRED_COLUMNS.items()
        if required - columns.get(table, set())
    }
    missing_indexes = {
        table: sorted(required - indexes.get(table, set()))
        for table, required in REQUIRED_INDEXES.items()
        if required - indexes.get(table, set())
    }
    if missing_tables or missing_columns or missing_indexes or version != "0018_video_analysis_tenant_idempotency":
        print(
            "SCHEMA_FAIL "
            f"missing_tables={missing_tables} "
            f"missing_columns={missing_columns} "
            f"missing_indexes={missing_indexes} "
            f"version_ok={version == '0018_video_analysis_tenant_idempotency'}"
        )
        return 1
    if "content_drafts" in tables:
        print("SCHEMA_FAIL excluded_table_present=content_drafts")
        return 1
    print(f"SCHEMA_OK revision=0018_video_analysis_tenant_idempotency tables={len(EXPECTED_TABLES) - 1}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
