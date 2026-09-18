"""Offline/explicit restore drill for a PostgreSQL custom-format backup.

Without ``--apply`` this only validates the archive.  With ``--apply`` it
restores into the explicitly named disposable database, then verifies Alembic
head and a read from ``pilot_uploads``.  Never point it at production.
"""

from __future__ import annotations

import argparse
import hashlib
import os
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate or restore an Auto-Post PostgreSQL backup")
    parser.add_argument("backup", type=Path)
    parser.add_argument("--database", help="disposable target database name")
    parser.add_argument("--apply", action="store_true", help="actually restore; requires --database")
    parser.add_argument("--expected-head", default="0018_video_analysis_tenant_idempotency")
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
    print(f"restore drill passed: schema={revision}, pilot_uploads readable")


if __name__ == "__main__":
    main()
