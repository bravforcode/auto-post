from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _env(monkeypatch, **values: str) -> None:
    for key in (
        "STAGING_BASE_URL",
        "OFFSITE_BACKUP_URI",
        "RESTORE_DRILL_ARCHIVE",
        "ROLLBACK_TARGET",
        "ROLLBACK_BACKEND_IMAGE",
        "ROLLBACK_FRONTEND_IMAGE",
        "ROLLBACK_BACKUP_IMAGE",
        "ROLLBACK_RECEIPT",
        "CANARY_PROVIDER",
        "CANARY_ASSET",
        "CANARY_RECEIPT",
        "CANARY_PRIVACY",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_safe_report_blocks_when_external_gates_are_unconfigured(monkeypatch):
    from scripts import production_readiness

    _env(monkeypatch)
    report = production_readiness.collect_report()

    assert report["ready"] is False
    assert all(item["status"] == "blocked" for item in report["gates"])


def test_staging_gate_requires_https_and_rejects_known_production_url(monkeypatch):
    from scripts import production_readiness

    _env(monkeypatch, STAGING_BASE_URL="https://auto-post-th.fly.dev")
    report = production_readiness.collect_report()

    staging = next(item for item in report["gates"] if item["name"] == "staging_https")
    assert staging["status"] == "blocked"
    assert "staging" in staging["reason"].lower()


def test_safe_report_accepts_complete_non_live_configuration(monkeypatch, tmp_path: Path):
    from scripts import production_readiness

    archive = tmp_path / "auto-post-test.dump"
    archive.write_bytes(b"disposable backup")
    archive.with_name(archive.name + ".sha256").write_text(
        f"{production_readiness.sha256_file(archive)}  {archive.name}\n",
        encoding="ascii",
    )
    asset = tmp_path / "canary.mp4"
    asset.write_bytes(b"rights-cleared fixture")
    images = {
        "ROLLBACK_BACKEND_IMAGE": "ghcr.io/example/backend:v1@sha256:" + "a" * 64,
        "ROLLBACK_FRONTEND_IMAGE": "ghcr.io/example/frontend:v1@sha256:" + "b" * 64,
        "ROLLBACK_BACKUP_IMAGE": "ghcr.io/example/backup:v1@sha256:" + "c" * 64,
    }
    restore_receipt = tmp_path / "restore-receipt.json"
    rollback_receipt = tmp_path / "rollback-receipt.json"
    canary_receipt = tmp_path / "canary-receipt.json"
    restore_receipt.write_text(
        json.dumps(
            {
                "status": "passed",
                "archive_sha256": production_readiness.sha256_file(archive),
                "offsite_uri": "s3://bucket/private",
                "encrypted": True,
                "immutable": True,
                "immutable_until": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
                "restore_target": "auto_post_restore",
                "migration_head": "0018_video_analysis_tenant_idempotency",
                "row_counts_match": True,
                "row_counts": {"pilot_uploads": 0},
            }
        ),
        encoding="utf-8",
    )
    rollback_receipt.write_text(
        json.dumps(
            {
                "status": "passed",
                "target": "compose://staging.example.com",
                "prior_release_tag": "v1.2.3",
                "backend_image": images["ROLLBACK_BACKEND_IMAGE"],
                "frontend_image": images["ROLLBACK_FRONTEND_IMAGE"],
                "backup_image": images["ROLLBACK_BACKUP_IMAGE"],
                "scheduler_stopped": True,
                "health": {"api": "ok", "worker": "ok", "monitor": "ok", "caddy": "ok"},
                "verified_at": datetime.now(timezone.utc).isoformat(),
            }
        ),
        encoding="utf-8",
    )
    canary_receipt.write_text(
        json.dumps(
            {
                "status": "passed",
                "provider": "youtube",
                "privacy_status": "private",
                "observed_visibility": "private",
                "video_id": "video-123",
                "channel_id": "channel-123",
                "asset_sha256": production_readiness.sha256_file(asset),
            }
        ),
        encoding="utf-8",
    )
    _env(
        monkeypatch,
        STAGING_BASE_URL="https://staging.example.com",
        STAGING_RECEIPT=str(restore_receipt),
        OFFSITE_BACKUP_URI="s3://bucket/private",
        RESTORE_DRILL_ARCHIVE=str(archive),
        ROLLBACK_TARGET="compose://staging.example.com",
        ROLLBACK_RECEIPT=str(rollback_receipt),
        CANARY_PROVIDER="youtube",
        CANARY_ASSET=str(asset),
        CANARY_RECEIPT=str(canary_receipt),
        CANARY_PRIVACY="private",
        OFFSITE_RESTORE_RECEIPT=str(restore_receipt),
        **images,
    )
    monkeypatch.setenv("STAGING_RECEIPT", str(tmp_path / "staging-receipt.json"))
    Path(str(tmp_path / "staging-receipt.json")).write_text(
        json.dumps(
            {
                "status": "passed",
                "target_url": "https://staging.example.com",
                "environment": "staging",
                "readyz_ok": True,
                "worker_status": "ok",
                "auth_verified": True,
                "cors_origin": "https://staging.example.com",
            }
        ),
        encoding="utf-8",
    )

    class _ReadyResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, _limit):
            return json.dumps(
                {
                    "ok": True,
                    "checks": {"db": "ok", "broker": "ok", "analysis_worker": "ok"},
                }
            ).encode("utf-8")

    monkeypatch.setattr(
        production_readiness.urllib.request,
        "urlopen",
        lambda *args, **kwargs: _ReadyResponse(),
    )

    report = production_readiness.collect_report(probe_staging=True)

    assert report["ready"] is True
    assert all(item["status"] == "ready" for item in report["gates"])


def test_offsite_gate_rejects_local_file_uri_and_bare_receipt(monkeypatch, tmp_path: Path):
    from scripts import production_readiness

    archive = tmp_path / "backup.dump"
    archive.write_bytes(b"backup")
    archive.with_name(archive.name + ".sha256").write_text(
        f"{production_readiness.sha256_file(archive)}  {archive.name}\n",
        encoding="ascii",
    )
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({"status": "passed"}), encoding="utf-8")
    _env(
        monkeypatch,
        OFFSITE_BACKUP_URI="file://" + str(tmp_path),
        RESTORE_DRILL_ARCHIVE=str(archive),
        OFFSITE_RESTORE_RECEIPT=str(receipt),
    )

    report = production_readiness.collect_report()

    offsite = next(item for item in report["gates"] if item["name"] == "offsite_restore")
    assert offsite["status"] == "blocked"


def test_provider_gate_rejects_non_youtube_or_unverified_receipt(monkeypatch, tmp_path: Path):
    from scripts import production_readiness

    asset = tmp_path / "canary.mp4"
    asset.write_bytes(b"fixture")
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({"status": "passed"}), encoding="utf-8")
    _env(
        monkeypatch,
        CANARY_PROVIDER="meta",
        CANARY_ASSET=str(asset),
        CANARY_RECEIPT=str(receipt),
        CANARY_PRIVACY="unlisted",
    )

    report = production_readiness.collect_report()

    canary = next(item for item in report["gates"] if item["name"] == "provider_canary")
    assert canary["status"] == "blocked"


def test_json_report_never_contains_secret_like_values(monkeypatch):
    from scripts import production_readiness

    _env(monkeypatch, STAGING_BASE_URL="https://staging.example.com")
    monkeypatch.setenv("OFFSITE_BACKUP_URI", "s3://bucket/private")
    report = json.dumps(production_readiness.collect_report(), sort_keys=True)

    assert "AWS_SECRET_ACCESS_KEY" not in report
    assert "password" not in report.lower()
    assert "token" not in report.lower()


def test_operator_docs_define_the_single_safe_gate():
    root = Path(__file__).resolve().parents[1]
    text = (root / "docs" / "PRODUCTION_READINESS.md").read_text(encoding="utf-8")
    workflow = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "scripts/production_readiness.py --json" in text
    assert "OFFSITE_RESTORE_RECEIPT" in text
    assert "ROLLBACK_RECEIPT" in text
    assert "CANARY_RECEIPT" in text
    assert "does not" in text and "deploy" in text
    assert "scripts/production_readiness.py --json" in workflow
