"""Fail closed when release images or GitHub Actions use mutable refs."""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IMAGE_FILES = (
    "Dockerfile",
    "backend/Dockerfile",
    "frontend/Dockerfile",
    "docker/backup.Dockerfile",
    "docker-compose.yml",
    "docker-compose.prod.yml",
    ".github/workflows/ci.yml",
    ".github/workflows/release-evidence.yml",
)
WORKFLOW_FILES = (
    ".github/workflows/ci.yml",
    ".github/workflows/deploy.yml",
    ".github/workflows/multi-batch.yml",
    ".github/workflows/release-evidence.yml",
)
SHA256_RE = re.compile(r"@sha256:[0-9a-f]{64}(?:\s|$)", re.IGNORECASE)
ACTION_RE = re.compile(r"^\s*uses:\s*([^\s#]+)")
TOOL_IMAGE_RE = re.compile(r"^\s*[A-Z][A-Z0-9_]*_IMAGE:\s*(\S+)")
IMMUTABLE_IMAGE_ALIAS_RE = re.compile(r"^\*(?:backend|frontend|backup)_image$")
COMPOSE_IMAGE_ANCHORS = {
    "backend": "BACKEND_IMAGE",
    "frontend": "FRONTEND_IMAGE",
    "backup": "BACKUP_IMAGE",
}


def _image_references(path: Path) -> list[str]:
    references: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("FROM "):
            references.append(stripped.split()[1])
        elif stripped.startswith("image:"):
            references.append(stripped.split("image:", 1)[1].strip())
        else:
            match = re.search(r"--from=([^\s]+)", stripped)
            if match and "/" in match.group(1):
                references.append(match.group(1))
    return references


def _check_images(errors: list[str]) -> None:
    for relative in IMAGE_FILES:
        path = ROOT / relative
        for reference in _image_references(path):
            if IMMUTABLE_IMAGE_ALIAS_RE.fullmatch(reference):
                continue
            if not SHA256_RE.search(reference + "\n"):
                errors.append(f"{relative}: mutable image reference {reference}")
        if relative == ".github/workflows/release-evidence.yml":
            for line in path.read_text(encoding="utf-8").splitlines():
                match = TOOL_IMAGE_RE.match(line)
                if match and not SHA256_RE.search(match.group(1) + "\n"):
                    errors.append(f"{relative}: mutable tool image reference {match.group(1)}")
        if relative == "docker-compose.prod.yml":
            text = path.read_text(encoding="utf-8")
            for service, variable in COMPOSE_IMAGE_ANCHORS.items():
                expected = f"{service}: &{service}_image ${{{variable}:?"
                if expected not in text:
                    errors.append(
                        f"{relative}: {service} image must require {variable}"
                    )


def _check_actions(errors: list[str]) -> None:
    for relative in WORKFLOW_FILES:
        path = ROOT / relative
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = ACTION_RE.match(line)
            if not match:
                continue
            reference = match.group(1)
            if reference.startswith("./"):
                continue
            if re.search(r"@[0-9a-f]{40}(?:$|\s|#)", reference, re.IGNORECASE) is None:
                errors.append(f"{relative}:{line_number}: mutable action reference {reference}")
        text = path.read_text(encoding="utf-8")
        for marker in ("type=raw,value=latest", "@master", "@main"):
            if marker in text:
                errors.append(f"{relative}: forbidden mutable marker {marker}")


def main() -> int:
    errors: list[str] = []
    _check_images(errors)
    _check_actions(errors)
    if errors:
        print("release pin verification failed:")
        print("\n".join(f"- {error}" for error in errors))
        return 1
    print("release pin verification passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
