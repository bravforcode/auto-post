"""Fail closed when production Compose image refs are not immutable."""

from __future__ import annotations

import os
import re
import sys


REQUIRED_IMAGES = ("BACKEND_IMAGE", "FRONTEND_IMAGE", "BACKUP_IMAGE")
IMMUTABLE_REF = re.compile(r"^.+@sha256:[0-9a-f]{64}$", re.IGNORECASE)


def main() -> int:
    errors: list[str] = []
    for name in REQUIRED_IMAGES:
        value = os.environ.get(name, "").strip()
        if not value:
            errors.append(f"{name} is missing")
        elif not IMMUTABLE_REF.fullmatch(value):
            errors.append(f"{name} must be an immutable @sha256 digest reference")
    if errors:
        print("production Compose image verification failed:")
        print("\n".join(f"- {error}" for error in errors))
        return 1
    print("production Compose image verification passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
