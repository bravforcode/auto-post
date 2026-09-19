"""Fail-closed, no-side-effect production-readiness gate.

This command validates the evidence needed for the external release gates
without deploying, uploading, restoring into a database, or publishing to a
provider.  Use the existing runbooks for the explicit operator actions, then
provide their redacted receipt files to this gate.

Examples::

    python scripts/production_readiness.py --json
    python scripts/production_readiness.py --probe-staging

The report deliberately contains configuration state and receipt status only;
it never prints credential values, DSNs, or provider response bodies.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
KNOWN_PRODUCTION_HOSTS = {"auto-post-th.fly.dev"}
OFFSITE_SCHEMES = {"b2", "https", "r2", "s3"}
EXPECTED_MIGRATION_HEAD = "0018_video_analysis_tenant_idempotency"
IMMUTABLE_IMAGE = "@sha256:"
REQUIRED_ROLLBACK_IMAGES = (
    "ROLLBACK_BACKEND_IMAGE",
    "ROLLBACK_FRONTEND_IMAGE",
    "ROLLBACK_BACKUP_IMAGE",
)


def _value(name: str) -> str:
    return os.environ.get(name, "").strip()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _gate(name: str, status: str, reason: str) -> dict[str, str]:
    return {"name": name, "status": status, "reason": reason}


def _https_host(value: str) -> tuple[str | None, str | None]:
    try:
        parsed = urllib.parse.urlparse(value)
    except ValueError:
        return None, "invalid URL"
    try:
        hostname = parsed.hostname
    except ValueError:
        return None, "invalid URL"
    if parsed.scheme != "https" or not hostname:
        return None, "URL must use HTTPS"
    if parsed.username or parsed.password:
        return None, "URL must not contain credentials"
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address and (address.is_loopback or address.is_private or address.is_link_local):
        return None, "URL must not target a private address"
    return hostname.lower(), None


def _read_receipt(name: str) -> dict[str, Any] | None:
    path = Path(_value(name))
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _receipt_status(receipt: dict[str, Any] | None) -> bool:
    return receipt is not None and receipt.get("status") == "passed"


def _valid_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _future_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed > datetime.now(timezone.utc)


def _staging_gate(*, probe: bool) -> dict[str, str]:
    value = _value("STAGING_BASE_URL")
    if not value:
        return _gate("staging_https", "blocked", "STAGING_BASE_URL is not configured")
    host, error = _https_host(value)
    if error:
        return _gate("staging_https", "blocked", error)
    assert host is not None
    if host in KNOWN_PRODUCTION_HOSTS:
        return _gate("staging_https", "blocked", "configured host is not a staging target")
    receipt = _read_receipt("STAGING_RECEIPT")
    if not _receipt_status(receipt):
        return _gate("staging_https", "blocked", "staging evidence receipt is not verified")
    assert receipt is not None
    if any(
        (
            receipt.get("target_url") != value,
            receipt.get("environment") != "staging",
            receipt.get("readyz_ok") is not True,
            receipt.get("worker_status") != "ok",
            receipt.get("auth_verified") is not True,
            not isinstance(receipt.get("cors_origin"), str)
            or not receipt["cors_origin"].startswith("https://"),
        )
    ):
        return _gate("staging_https", "blocked", "staging receipt lacks strict readiness evidence")
    if not probe:
        return _gate("staging_https", "blocked", "staging HTTPS probe is required")
    endpoint = value.rstrip("/") + "/readyz"
    request = urllib.request.Request(endpoint, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = response.read(64 * 1024)
            status = response.status
    except (OSError, urllib.error.URLError, TimeoutError):
        return _gate("staging_https", "failed", "HTTPS readiness probe failed")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}
    checks = payload.get("checks", {}) if isinstance(payload, dict) else {}
    if not (
        status == 200
        and payload.get("ok") is True
        and checks.get("db") == "ok"
        and checks.get("broker") == "ok"
        and checks.get("analysis_worker") == "ok"
    ):
        return _gate("staging_https", "failed", "HTTPS readiness response is not ready")
    return _gate("staging_https", "ready", "strict HTTPS readiness probe passed")


def _checksum_ok(archive: Path) -> bool:
    sidecar = archive.with_name(archive.name + ".sha256")
    if not sidecar.is_file():
        return False
    try:
        fields = sidecar.read_text(encoding="ascii").strip().split()
        actual = sha256_file(archive)
    except (OSError, UnicodeDecodeError):
        return False
    return bool(fields) and fields[0].lower() == actual


def _offsite_gate() -> dict[str, str]:
    uri = _value("OFFSITE_BACKUP_URI")
    archive_name = _value("RESTORE_DRILL_ARCHIVE")
    if not uri or not archive_name:
        return _gate(
            "offsite_restore",
            "blocked",
            "OFFSITE_BACKUP_URI and RESTORE_DRILL_ARCHIVE are required",
        )
    parsed = urllib.parse.urlparse(uri)
    if parsed.scheme not in OFFSITE_SCHEMES or parsed.username or parsed.password:
        return _gate("offsite_restore", "blocked", "offsite URI is invalid")
    archive = Path(archive_name)
    if not archive.is_file() or not _checksum_ok(archive):
        return _gate("offsite_restore", "blocked", "restore archive checksum is not verified")
    receipt = _read_receipt("OFFSITE_RESTORE_RECEIPT")
    if not _receipt_status(receipt):
        return _gate("offsite_restore", "blocked", "remote restore receipt is not verified")
    assert receipt is not None
    try:
        expected_sha = sha256_file(archive)
    except OSError:
        return _gate("offsite_restore", "blocked", "restore archive cannot be read")
    counts = receipt.get("row_counts")
    if any(
        (
            receipt.get("archive_sha256") != expected_sha,
            receipt.get("offsite_uri") != uri,
            receipt.get("encrypted") is not True,
            receipt.get("immutable") is not True,
            not _future_timestamp(receipt.get("immutable_until")),
            not isinstance(receipt.get("restore_target"), str)
            or not receipt["restore_target"].strip(),
            receipt.get("migration_head") != EXPECTED_MIGRATION_HEAD,
            receipt.get("row_counts_match") is not True,
            not isinstance(counts, dict)
            or not counts
            or any(not isinstance(value, int) or value < 0 for value in counts.values()),
        )
    ):
        return _gate("offsite_restore", "blocked", "restore receipt is not bound to verified evidence")
    return _gate("offsite_restore", "ready", "remote archive and restore evidence verified")


def _immutable_image(value: str) -> bool:
    if IMMUTABLE_IMAGE not in value:
        return False
    digest = value.rsplit(IMMUTABLE_IMAGE, 1)[1]
    return len(digest) == 64 and all(char in "0123456789abcdefABCDEF" for char in digest)


def _rollback_gate() -> dict[str, str]:
    missing = [name for name in REQUIRED_ROLLBACK_IMAGES if not _value(name)]
    if missing or not _value("ROLLBACK_TARGET"):
        return _gate("rollback", "blocked", "rollback target and immutable images are required")
    if any(not _immutable_image(_value(name)) for name in REQUIRED_ROLLBACK_IMAGES):
        return _gate("rollback", "blocked", "rollback images must use immutable digests")
    receipt = _read_receipt("ROLLBACK_RECEIPT")
    if not _receipt_status(receipt):
        return _gate("rollback", "blocked", "rollback rehearsal receipt is not verified")
    assert receipt is not None
    health = receipt.get("health")
    if any(
        (
            receipt.get("target") != _value("ROLLBACK_TARGET"),
            not isinstance(receipt.get("prior_release_tag"), str)
            or not receipt["prior_release_tag"].startswith("v"),
            receipt.get("backend_image") != _value("ROLLBACK_BACKEND_IMAGE"),
            receipt.get("frontend_image") != _value("ROLLBACK_FRONTEND_IMAGE"),
            receipt.get("backup_image") != _value("ROLLBACK_BACKUP_IMAGE"),
            receipt.get("scheduler_stopped") is not True,
            not isinstance(health, dict)
            or any(health.get(name) != "ok" for name in ("api", "worker", "monitor", "caddy")),
            not _valid_timestamp(receipt.get("verified_at")),
        )
    ):
        return _gate("rollback", "blocked", "rollback receipt is not bound to service evidence")
    return _gate("rollback", "ready", "target, immutable images, and recovery evidence verified")


def _canary_gate() -> dict[str, str]:
    provider = _value("CANARY_PROVIDER").lower()
    asset_name = _value("CANARY_ASSET")
    privacy = _value("CANARY_PRIVACY").lower()
    if provider != "youtube":
        return _gate("provider_canary", "blocked", "production canary must use YouTube")
    if not asset_name or not Path(asset_name).is_file():
        return _gate("provider_canary", "blocked", "rights-cleared canary asset is required")
    try:
        asset_path = Path(asset_name)
        asset_size = asset_path.stat().st_size
        asset_sha = sha256_file(asset_path)
    except OSError:
        return _gate("provider_canary", "blocked", "canary asset cannot be read")
    if asset_size == 0:
        return _gate("provider_canary", "blocked", "canary asset is empty")
    if privacy != "private":
        return _gate("provider_canary", "blocked", "canary visibility must be private")
    receipt = _read_receipt("CANARY_RECEIPT")
    if not _receipt_status(receipt):
        return _gate("provider_canary", "blocked", "provider canary receipt is not verified")
    assert receipt is not None
    if any(
        (
            receipt.get("provider") != "youtube",
            receipt.get("privacy_status") != "private",
            receipt.get("observed_visibility") != "private",
            not isinstance(receipt.get("video_id"), str) or not receipt["video_id"].strip(),
            not isinstance(receipt.get("channel_id"), str) or not receipt["channel_id"].strip(),
            receipt.get("asset_sha256") != asset_sha,
        )
    ):
        return _gate("provider_canary", "blocked", "canary receipt is not bound to provider evidence")
    return _gate("provider_canary", "ready", "private YouTube canary evidence verified")


def collect_report(*, probe_staging: bool = False) -> dict[str, Any]:
    """Return a safe report; no provider or database mutation occurs."""
    gates = [
        _staging_gate(probe=probe_staging),
        _offsite_gate(),
        _rollback_gate(),
        _canary_gate(),
    ]
    return {
        "schema_version": "1",
        "ready": all(item["status"] == "ready" for item in gates),
        "live_actions": [],
        "gates": gates,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument(
        "--probe-staging",
        action="store_true",
        help="perform one bounded GET /readyz against STAGING_BASE_URL",
    )
    args = parser.parse_args(argv)
    report = collect_report(probe_staging=args.probe_staging)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        print(f"production readiness={str(report['ready']).lower()}")
        for gate in report["gates"]:
            print(f"{gate['name']}: {gate['status']} — {gate['reason']}")
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
