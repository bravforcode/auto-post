"""Trust-boundary policy for public social-video analysis.

The worker may be feature-rich, but the API owns consent and transport policy.
Keep this module dependency-light so it can be exercised without a database or
live provider.
"""
from __future__ import annotations

import ntpath
import posixpath
import hashlib
import json
import ipaddress
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse


@dataclass(frozen=True, slots=True)
class AnalysisConsent:
    """Immutable-at-job-creation consent snapshot."""

    allow_cloud_media: bool = False
    allow_transcript_egress: bool = False
    save_media: bool = False
    redact_pii: bool = True

    @classmethod
    def from_options(cls, options: Any) -> "AnalysisConsent":
        if isinstance(options, dict):
            get = options.get
        else:
            def get(key: str, default: Any = None) -> Any:
                return getattr(options, key, default)
        return cls(
            allow_cloud_media=bool(get("allow_cloud_media", False)),
            allow_transcript_egress=bool(get("allow_transcript_egress", False)),
            save_media=bool(get("save_media", False)),
            redact_pii=bool(get("redact_pii", True)),
        )

    def as_dict(self) -> dict[str, bool]:
        return {
            "allow_cloud_media": self.allow_cloud_media,
            "allow_transcript_egress": self.allow_transcript_egress,
            "save_media": self.save_media,
            "redact_pii": self.redact_pii,
        }


class ProviderRuntimeState:
    """Safe provider state; deliberately contains no credential fields."""

    __slots__ = (
        "provider",
        "configured",
        "reachable",
        "authenticated",
        "verified",
        "used",
        "detail",
    )

    def __init__(
        self,
        *,
        provider: str,
        configured: bool | None = None,
        reachable: bool | None = None,
        authenticated: bool | None = None,
        verified: bool = False,
        used: bool = False,
        detail: str | None = None,
    ) -> None:
        self.provider = str(provider)
        self.configured = configured
        self.reachable = reachable
        self.authenticated = authenticated
        self.verified = bool(verified)
        self.used = bool(used)
        self.detail = _safe_detail(detail)

    def safe_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "configured": self.configured,
            "reachable": self.reachable,
            "authenticated": self.authenticated,
            "verified": self.verified,
            "used": self.used,
            "detail": self.detail,
        }


def _safe_detail(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    for marker in ("authorization", "api_key", "access_token", "refresh_token", "secret", "password"):
        if marker in text.lower():
            return "provider detail redacted"
    return text[:500]


def validate_analysis_options(options: Any) -> None:
    """Reject consent/path combinations that violate the trust boundary."""
    if getattr(options, "allow_transcript_egress", False) and not getattr(options, "redact_pii", True):
        raise ValueError("allow_transcript_egress requires redact_pii=true")

    raw_dir = str(getattr(options, "save_media_dir", "") or "").strip()
    if not raw_dir:
        return
    if "\x00" in raw_dir or ntpath.isabs(raw_dir) or posixpath.isabs(raw_dir):
        raise ValueError("save_media_dir must be a relative worker-managed path")
    parts = [part for part in raw_dir.replace("\\", "/").split("/") if part]
    if any(part in {".", ".."} for part in parts):
        raise ValueError("save_media_dir must stay inside the worker-managed root")
    if len(raw_dir) > 240:
        raise ValueError("save_media_dir is too long")


def validate_public_source_url(value: str, *, resolve: bool = False) -> str:
    """Validate a public media URL, optionally checking its current DNS answer.

    URL validation at job creation rejects obvious local targets. The worker
    boundary additionally resolves the hostname immediately before forwarding
    the job; worker-side connect/redirect checks remain required because DNS
    answers can change after this control-plane check.
    """
    raw = str(value or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("url must be an http(s) public URL")
    if parsed.username or parsed.password:
        raise ValueError("URL credentials are not accepted")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain", "ip6-localhost"} or host.endswith(
        (".local", ".internal", ".home.arpa", ".lan")
    ):
        raise ValueError("private/local URLs are not accepted")
    try:
        parsed_port = parsed.port
    except ValueError as exc:
        raise ValueError("URL port is invalid") from exc
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("private-network URLs are not accepted")
    if resolve and address is None:
        try:
            infos = socket.getaddrinfo(
                host,
                parsed_port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        except (OSError, ValueError) as exc:
            raise ValueError("source host could not be resolved") from exc
        addresses: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = set()
        for info in infos:
            try:
                addresses.add(ipaddress.ip_address(info[4][0]))
            except (IndexError, ValueError):
                continue
        if not addresses or any(not item.is_global for item in addresses):
            raise ValueError("source URL resolved to private-network address")
    return raw


def validate_worker_transport(*, environment: str, worker_url: str, worker_token: str) -> None:
    """Require authenticated HTTPS transport outside local development."""
    parsed = urlparse(str(worker_url or ""))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("VIDEO_ANALYSIS_WORKER_URL must be an http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("VIDEO_ANALYSIS_WORKER_URL cannot contain credentials")
    if str(environment).lower() in {"production", "staging"}:
        if parsed.scheme != "https":
            raise ValueError("production analysis worker requires HTTPS")
        if not str(worker_token or "").strip():
            raise ValueError("production analysis worker requires a token")


def result_hash(result: dict[str, Any]) -> str:
    """Hash the exact persisted result without exposing its contents."""
    encoded = json.dumps(result, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def publish_blockers(
    result: dict[str, Any],
    requested_options: Any,
    *,
    analysis_review_status: str = "pending",
    cleanup_status: str = "not_applicable",
    expected_result_hash: str | None = None,
) -> list[str]:
    """Combine evidence, review, cleanup, and immutable-snapshot gates."""
    from backend.video_analysis.readiness import evaluate_analysis_readiness

    blockers = list(evaluate_analysis_readiness(result, requested_options)["blocking_reasons"])
    if analysis_review_status != "approved":
        blockers.append("analysis_review_pending")
    if cleanup_status in {"pending", "failed"}:
        blockers.append(f"cleanup_{cleanup_status}")
    if expected_result_hash and result_hash(result) != expected_result_hash:
        blockers.append("analysis_snapshot_changed")
    return list(dict.fromkeys(blockers))
