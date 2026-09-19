"""Create a compressed PostgreSQL backup and retain the newest N days.

The script has no application dependencies so the ``postgres:16`` backup
container can run it with the server-matched ``pg_dump`` binary.  It sends an
SMTP alert on failure when SMTP_* variables are configured.
"""

from __future__ import annotations

import hashlib
import os
import smtplib
import ssl
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path


def _secret(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    path = os.getenv(f"{name}_FILE", "").strip()
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _alert(subject: str, body: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    recipients = [item.strip() for item in os.getenv("SMTP_TO", "").split(",") if item.strip()]
    if not (host and sender and recipients):
        return
    message = EmailMessage()
    message["Subject"] = f"[Auto-Post] {subject}"
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(body)
    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as client:
            client.ehlo()
            if os.getenv("SMTP_USE_TLS", "true").lower() not in {"0", "false", "no"}:
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
            username = os.getenv("SMTP_USERNAME", "").strip()
            if username:
                client.login(username, _secret("SMTP_PASSWORD"))
            client.send_message(message)
    except Exception as exc:  # Backup failure remains the primary error.
        print(f"smtp alert failed: {exc}", file=sys.stderr)


def backup() -> Path:
    backup_dir = Path(os.getenv("BACKUP_DIR", "/backups")).resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    retention_days = int(os.getenv("BACKUP_RETENTION_DAYS", "14"))
    if retention_days < 1:
        raise ValueError("BACKUP_RETENTION_DAYS must be at least 1")

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = backup_dir / f"auto-post-{timestamp}.dump"
    checksum = target.with_name(target.name + ".sha256")
    temporary_fd, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".part", dir=backup_dir
    )
    os.close(temporary_fd)
    temporary = Path(temporary_name)
    checksum_temporary = temporary.with_suffix(".sha256.part")
    env = os.environ.copy()
    password = _secret("POSTGRES_PASSWORD")
    if password:
        env["PGPASSWORD"] = password
    command = [
        "pg_dump",
        "--format=custom",
        "--compress=9",
        "--no-owner",
        "--file",
        str(temporary),
        "--host",
        os.getenv("PGHOST", "postgres"),
        "--port",
        os.getenv("PGPORT", "5432"),
        "--username",
        os.getenv("PGUSER", "auto_post"),
        os.getenv("PGDATABASE", "auto_post"),
    ]
    try:
        subprocess.run(command, env=env, check=True, capture_output=True, text=True)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError("pg_dump completed without a non-empty archive")
        digest = hashlib.sha256(temporary.read_bytes()).hexdigest()
        checksum_temporary.write_text(f"{digest}  {target.name}\n", encoding="ascii")
        os.replace(temporary, target)
        os.replace(checksum_temporary, checksum)
    finally:
        temporary.unlink(missing_ok=True)
        checksum_temporary.unlink(missing_ok=True)

    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    for archive in backup_dir.glob("auto-post-*.dump"):
        if datetime.fromtimestamp(archive.stat().st_mtime, UTC) < cutoff:
            archive.unlink()
            archive.with_name(archive.name + ".sha256").unlink(missing_ok=True)
    return target


def main() -> None:
    try:
        archive = backup()
    except Exception as exc:
        _alert("Postgres backup failed", f"error={exc}")
        print(f"backup failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"backup complete: {archive}")


if __name__ == "__main__":
    main()
