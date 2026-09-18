from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest


def test_backup_publishes_archive_and_sha256_atomically(monkeypatch, tmp_path: Path) -> None:
    from scripts import backup_postgres

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    monkeypatch.setenv("BACKUP_RETENTION_DAYS", "14")

    def fake_run(command, **kwargs):
        target = Path(command[command.index("--file") + 1])
        target.write_bytes(b"disposable dump")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(backup_postgres.subprocess, "run", fake_run)

    archive = backup_postgres.backup()
    checksum = archive.with_name(archive.name + ".sha256")

    assert archive.read_bytes() == b"disposable dump"
    assert checksum.read_text(encoding="ascii").startswith(
        hashlib.sha256(b"disposable dump").hexdigest()
    )
    assert not list(tmp_path.glob("*.part"))


def test_failed_dump_leaves_no_published_archive(monkeypatch, tmp_path: Path) -> None:
    from scripts import backup_postgres

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))

    def fake_run(command, **kwargs):
        raise subprocess.CalledProcessError(1, command, stderr="pg_dump failed")

    monkeypatch.setattr(backup_postgres.subprocess, "run", fake_run)

    with pytest.raises(subprocess.CalledProcessError):
        backup_postgres.backup()

    assert not list(tmp_path.glob("*.dump"))
    assert not list(tmp_path.glob("*.sha256"))
    assert not list(tmp_path.glob("*.part"))


def test_restore_checksum_mismatch_fails_before_restore(tmp_path: Path) -> None:
    from scripts import restore_drill

    archive = tmp_path / "auto-post-test.dump"
    archive.write_bytes(b"archive")
    archive.with_name(archive.name + ".sha256").write_text(
        "0" * 64 + "  " + archive.name + "\n",
        encoding="ascii",
    )

    with pytest.raises(SystemExit, match="checksum"):
        restore_drill._verify_checksum(archive)


def test_backup_loop_does_not_swallow_failures() -> None:
    text = Path("scripts/backup_loop.sh").read_text(encoding="utf-8")
    assert "|| true" not in text
