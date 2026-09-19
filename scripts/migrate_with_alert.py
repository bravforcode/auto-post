"""Run Alembic in the one-shot production container and alert on failure."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _notify_failure(output: str) -> None:
    """SMTP is best-effort; a failed migration remains the authoritative exit."""
    try:
        from backend.app.notifications import send_alert

        send_alert("database migration failed", output[-4_000:])
    except Exception:
        # This process must preserve Alembic's original failure even if a
        # malformed SMTP setting prevents the notification helper from loading.
        pass


def main() -> None:
    command = [sys.executable, "-m", "alembic", "upgrade", "head"]
    result = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.returncode:
        _notify_failure(
            "command=alembic upgrade head\n"
            f"exit_code={result.returncode}\n{result.stdout or '(no output)'}"
        )
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
