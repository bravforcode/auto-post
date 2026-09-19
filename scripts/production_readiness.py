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
OFFSITE_SCHEMES = {"b2", "file", "https", "r2", "s3"}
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
    if parsed.scheme != "https" or not parsed.hostname:
        return None, "URL must use HTTPS"
    if parsed.username or parsed.password:
        return None, "URL must not contain credentials"
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        address = None
    if address and (address.is_loopback or address.is_private or address.is_link_local):
        return None, "URL must not target a private address"
    return parsed.hostname.lower(), None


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
    if not probe:
        return _gate("staging_https", "ready", "HTTPS URL configured; probe not requested")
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
    if status != 200 or payload.get("ok") is not True:
        return _gate("staging_https", "failed", "HTTPS readiness response is not ready")
    return _gate("staging_https", "ready", "HTTPS readiness probe passed")


def _checksum_ok(archive: Path) -> bool:
    sidecar = archive.with_name(archive.name + ".sha256")
    if not sidecar.is_file():
        return False
    fields = sidecar.read_text(encoding="ascii").strip().split()
    return bool(fields) and fields[0].lower() == sha256_file(archive)


def _receipt_passed(name: str) -> bool:
    path = Path(_value(name))
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and payload.get("status") == "passed"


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
    if parsed.scheme != "file" and not _receipt_passed("OFFSITE_RESTORE_RECEIPT"):
        return _gate(
            "offsite_restore",
            "blocked",
            "remote restore receipt is not verified",
        )
    return _gate("offsite_restore", "ready", "archive checksum and restore receipt verified")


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
    if not _receipt_passed("ROLLBACK_RECEIPT"):
        return _gate("rollback", "blocked", "rollback rehearsal receipt is not verified")
    return _gate("rollback", "ready", "target, immutable images, and rehearsal verified")


def _canary_gate() -> dict[str, str]:
    provider = _value("CANARY_PROVIDER").lower()
    asset_name = _value("CANARY_ASSET")
    privacy = _value("CANARY_PRIVACY").lower()
    if provider not in {"instagram", "meta", "tiktok", "youtube"}:
        return _gate("provider_canary", "blocked", "provider must be explicitly selected")
    if not asset_name or not Path(asset_name).is_file():
        return _gate("provider_canary", "blocked", "rights-cleared canary asset is required")
    if Path(asset_name).stat().st_size == 0:
        return _gate("provider_canary", "blocked", "canary asset is empty")
    if privacy not in {"private", "unlisted"}:
        return _gate("provider_canary", "blocked", "canary visibility must be private or unlisted")
    if not _receipt_passed("CANARY_RECEIPT"):
        return _gate("provider_canary", "blocked", "provider canary receipt is not verified")
    return _gate("provider_canary", "ready", "asset, restricted visibility, and receipt verified")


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
