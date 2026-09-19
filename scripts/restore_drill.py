"""Offline/explicit restore drill for a PostgreSQL custom-format backup.

Without ``--apply`` this only validates the archive.  With ``--apply`` it
restores into the explicitly named disposable database, then verifies Alembic
head and every table in the required source row-count manifest. Never point it
at production.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


def _run(command: list[str], *, env: dict[str, str]) -> str:
    completed = subprocess.run(command, env=env, check=True, text=True, capture_output=True)
    return completed.stdout.strip()


def _verify_checksum(archive: Path) -> None:
    sidecar = archive.with_name(archive.name + ".sha256")
    if not sidecar.exists():
        return
    fields = sidecar.read_text(encoding="ascii").strip().split()
    if not fields or len(fields[0]) != 64:
        raise SystemExit(f"restore drill failed: invalid checksum sidecar {sidecar.name}")
    actual = hashlib.sha256(archive.read_bytes()).hexdigest()
    if actual != fields[0].lower():
        raise SystemExit(
            f"restore drill failed: checksum mismatch for {archive.name}"
        )


def _verify_row_counts(
    database: str,
    expected: dict[str, int],
    *,
    env: dict[str, str],
) -> None:
    """Compare restored counts against an operator-created source manifest."""
    if not expected:
        raise SystemExit("restore drill failed: row-count manifest is empty")
    identifier = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    for table, expected_count in expected.items():
        if not identifier.fullmatch(table):
            raise SystemExit(f"restore drill failed: unsafe table name {table!r}")
        if not isinstance(expected_count, int) or expected_count < 0:
            raise SystemExit(f"restore drill failed: invalid expected row count for {table}")
        actual_text = _run(
            [
                "psql",
                "--dbname",
                database,
                "--tuples-only",
                "--command",
                f'SELECT count(*) FROM public."{table}"',
            ],
            env=env,
        )
        try:
            actual_count = int(actual_text.strip())
        except ValueError as exc:
            raise SystemExit(f"restore drill failed: invalid row count for {table}") from exc
        if actual_count != expected_count:
            raise SystemExit(
                f"restore drill failed: row count mismatch for {table} "
                f"(expected {expected_count}, got {actual_count})"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate or restore an Auto-Post PostgreSQL backup")
    parser.add_argument("backup", type=Path)
    parser.add_argument("--database", help="disposable target database name")
    parser.add_argument("--apply", action="store_true", help="actually restore; requires --database")
    parser.add_argument("--expected-head", default="0018_video_analysis_tenant_idempotency")
    parser.add_argument(
        "--expected-counts",
        type=Path,
        help="JSON source row-count manifest; required for a complete drill",
    )
    args = parser.parse_args()
    if not args.backup.is_file():
        raise SystemExit(f"backup not found: {args.backup}")
    _verify_checksum(args.backup)
    env = os.environ.copy()
    _run(["pg_restore", "--list", str(args.backup)], env=env)
    if not args.apply:
        print("archive structure valid (use --apply --database <disposable-db> for a full drill)")
        return
    if not args.database:
        raise SystemExit("--apply requires --database; never restore into an implicit target")
    _run(
        ["pg_restore", "--clean", "--if-exists", "--no-owner", "--dbname", args.database, str(args.backup)],
        env=env,
    )
    revision = _run(["psql", "--dbname", args.database, "--tuples-only", "--command", "SELECT version_num FROM alembic_version"], env=env)
    if revision != args.expected_head:
        raise SystemExit(f"restore drill failed: expected Alembic {args.expected_head}, got {revision!r}")
    _run(["psql", "--dbname", args.database, "--command", "SELECT count(*) FROM pilot_uploads"], env=env)
    if not args.expected_counts:
        raise SystemExit("restore drill failed: --expected-counts is required for a complete drill")
    try:
        expected = json.loads(args.expected_counts.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit("restore drill failed: invalid row-count manifest") from exc
    if not isinstance(expected, dict):
        raise SystemExit("restore drill failed: row-count manifest must be an object")
    _verify_row_counts(args.database, expected, env=env)
    print(f"restore drill passed: schema={revision}, row counts matched")


if __name__ == "__main__":
    main()
