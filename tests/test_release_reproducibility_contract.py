from __future__ import annotations

import subprocess
import sys
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_backend_builder_does_not_use_mutable_uv_latest() -> None:
    text = (ROOT / "backend/Dockerfile").read_text(encoding="utf-8")
    assert "ghcr.io/astral-sh/uv:latest" not in text
    assert "ghcr.io/astral-sh/uv:0.11.8" in text


def test_ci_validates_production_compose_graph() -> None:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "Validate production Compose graph" in text
    assert "docker compose" in text
    assert "docker-compose.prod.yml" in text
    assert "verify_release_compose.py" in text


def test_release_artifacts_use_immutable_image_and_action_refs() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/verify_release_pins.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_production_compose_checker_rejects_tag_only_image_refs() -> None:
    environment = os.environ.copy()
    for name in ("BACKEND_IMAGE", "FRONTEND_IMAGE", "BACKUP_IMAGE"):
        environment[name] = "ghcr.io/bravforcode/auto-post/service:v1.2.3"
    result = subprocess.run(
        [sys.executable, "scripts/verify_release_compose.py"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "immutable" in result.stdout


def test_production_compose_checker_accepts_digest_image_refs() -> None:
    environment = os.environ.copy()
    digest = "0" * 64
    for name, service in (
        ("BACKEND_IMAGE", "backend"),
        ("FRONTEND_IMAGE", "frontend"),
        ("BACKUP_IMAGE", "backup"),
    ):
        environment[name] = f"ghcr.io/bravforcode/auto-post/{service}:v1.2.3@sha256:{digest}"
    result = subprocess.run(
        [sys.executable, "scripts/verify_release_compose.py"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_release_evidence_workflow_is_gated_and_records_supply_chain_evidence() -> None:
    path = ROOT / ".github/workflows/release-evidence.yml"
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text
    assert "publish:" in text
    assert "actionlint" in text
    assert "syft" in text
    assert "trivy" in text
    assert "cosign sign" in text
    assert "provenance:" in text
    assert "sbom:" in text
    assert "@sha256:" in text
    assert "trivy-cache:/root/.cache/trivy" in text
    assert "--timeout 15m" in text
    assert "docker save" in text
    assert "docker load" in text
    assert "Push exact scanned image bytes" in text
    assert "sha256sum --check" in text
    assert "image identity changed during artifact transfer" in text
    assert "refusing to overwrite existing release tag" in text
    assert "registry.digest" in text
    assert "cosign verify" in text
    assert "environment: release" in text
    assert "fetch-depth: 0" in text
    assert "git merge-base --is-ancestor" in text
    assert "refs/heads/master" in text

    backend = (ROOT / "backend/Dockerfile").read_text(encoding="utf-8")
    frontend = (ROOT / "frontend/Dockerfile").read_text(encoding="utf-8")
    backup = (ROOT / "docker/backup.Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "image: *backend_image" in compose
    assert "image: *frontend_image" in compose
    assert "image: *backup_image" in compose
    assert "BACKEND_IMAGE:?" in compose
    assert "FRONTEND_IMAGE:?" in compose
    assert "BACKUP_IMAGE:?" in compose
    assert "build:" not in compose
    assert 'user: "0:0"' not in compose
    deploy = (ROOT / "docs/DEPLOY.md").read_text(encoding="utf-8")
    assert "BACKEND_IMAGE" in deploy
    assert "FRONTEND_IMAGE" in deploy
    assert "BACKUP_IMAGE" in deploy
    assert "docker-compose.prod.yml pull" in deploy
    assert "build --pull" not in deploy
    assert "python:3.12-alpine@sha256:" in backend
    assert "nginx:1.31.6-alpine3.24@sha256:" in frontend
    assert "mkdir -p /backups" in backup
    assert "rm -f /usr/local/bin/gosu" in backup
