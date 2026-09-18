"""Safe runtime probes and hard, process-local analysis budgets.

The control plane must be able to say whether a provider is configured,
reachable, authenticated, or actually verified without returning any secret or
provider response body.  The budget helper deliberately fails closed for an
oversized request and treats unknown billing as ``unmetered`` instead of
silently converting it to a zero-dollar receipt.
"""
from __future__ import annotations

import asyncio
import os
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from backend.video_analysis.policy import ProviderRuntimeState, validate_worker_transport


class AnalysisBudgetExceeded(ValueError):
    """A request or observed usage exceeded a configured hard ceiling."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class BudgetReservation:
    reservation_id: str
    frames: int
    chars: int
    seconds: int


_budget_lock = threading.Lock()
_reservations: dict[str, BudgetReservation] = {}


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _nonnegative_int(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return default


def _settings():
    from backend.app.config import get_settings

    return get_settings()


def _budget_limits() -> tuple[int, int, int, int]:
    settings = _settings()
    return (
        max(1, int(getattr(settings, "video_analysis_max_concurrent_jobs", 2) or 2)),
        max(1, int(getattr(settings, "video_analysis_max_frames", 3600) or 3600)),
        max(1, int(getattr(settings, "video_analysis_max_chars", 100_000) or 100_000)),
        max(1, int(getattr(settings, "video_analysis_max_seconds", 3_600) or 3_600)),
    )


def _requested_budget(options: Any) -> tuple[int, int, int]:
    _, max_frames, max_chars, max_seconds = _budget_limits()
    frames = _nonnegative_int(
        _get(options, "max_scan_frames", _get(options, "max_frames", max_frames)),
        max_frames,
    )
    chars = _nonnegative_int(_get(options, "max_chars", max_chars), max_chars)
    seconds = _nonnegative_int(
        _get(
            options,
            "max_duration_sec",
            _get(options, "max_seconds", _get(options, "duration_sec", max_seconds)),
        ),
        max_seconds,
    )
    # A zero supplied by a caller is not a meaningful bounded analysis; use the
    # configured maximum so it cannot bypass the ceiling.
    return max(1, frames), max(1, chars), max(1, seconds)


def reserve_analysis_budget(options: Any, *, reservation_id: str | None = None) -> BudgetReservation:
    """Reserve one bounded analysis slot and its worst-case stage budgets.

    This is intentionally process-local.  Celery's durable run lease remains
    the cross-process correctness boundary; this reservation is the cheap hard
    guard against one worker accepting an unbounded request.  The returned id
    is idempotent so a retrying task cannot double-count its own reservation.
    """
    rid = str(reservation_id or uuid.uuid4())
    frames, chars, seconds = _requested_budget(options)
    max_concurrent, max_frames, max_chars, max_seconds = _budget_limits()
    violations: list[str] = []
    if frames > max_frames:
        violations.append("frames")
    if chars > max_chars:
        violations.append("characters")
    if seconds > max_seconds:
        violations.append("seconds")
    if violations:
        raise AnalysisBudgetExceeded(
            "REQUEST_BUDGET_EXCEEDED",
            "analysis budget exceeded: " + ", ".join(violations),
        )
    reservation = BudgetReservation(rid, frames, chars, seconds)
    with _budget_lock:
        existing = _reservations.get(rid)
        if existing is not None:
            if existing != reservation:
                raise AnalysisBudgetExceeded(
                    "RESERVATION_CONFLICT",
                    "analysis budget reservation conflict",
                )
            return existing
        if len(_reservations) >= max_concurrent:
            raise AnalysisBudgetExceeded(
                "CONCURRENCY_LIMIT",
                "analysis budget exceeded: concurrent job limit reached",
            )
        _reservations[rid] = reservation
    return reservation


def release_analysis_budget(reservation_id: str) -> bool:
    with _budget_lock:
        return _reservations.pop(str(reservation_id), None) is not None


def record_analysis_usage(usage: Any) -> dict[str, Any]:
    """Return a safe usage receipt with explicit metering state.

    Only bounded counters and a provider label are retained.  A cost is
    considered metered only when the worker marks it verified and supplies a
    finite non-negative number.  All other cases are visibly ``unmetered``.
    """
    raw = usage if isinstance(usage, Mapping) else {}
    provider = str(raw.get("provider") or "unknown")[:32]
    output: dict[str, Any] = {"provider": provider}
    for source, target in (
        ("frames_decoded", "frames_decoded"),
        ("frames_extracted", "frames_extracted"),
        ("frames_ocr", "frames_ocr"),
        ("frames_vision", "frames_vision"),
        ("characters", "characters"),
        ("prompt_tokens", "prompt_tokens"),
        ("completion_tokens", "completion_tokens"),
        ("duration_sec", "duration_sec"),
    ):
        value = raw.get(source)
        if value is None:
            continue
        if source == "duration_sec":
            try:
                value = max(0.0, round(float(value), 3))
            except (TypeError, ValueError):
                continue
        else:
            value = _nonnegative_int(value)
        output[target] = value

    verified_cost = raw.get("cost_usd")
    try:
        verified_cost = float(verified_cost)
    except (TypeError, ValueError):
        verified_cost = None
    if verified_cost is not None and verified_cost >= 0 and raw.get("cost_usd_verified") is True:
        output.update({
            "billing_status": "metered",
            "cost_usd": round(verified_cost, 6),
            "cost_usd_verified": True,
        })
    else:
        output.update({
            "billing_status": "unmetered",
            "cost_usd": None,
            "cost_usd_verified": False,
        })
    _, max_frames, max_chars, max_seconds = _budget_limits()
    violations: list[str] = []
    if output.get("frames_decoded", 0) > max_frames:
        violations.append("frames")
    if output.get("characters", 0) > max_chars:
        violations.append("characters")
    if output.get("duration_sec", 0) > max_seconds:
        violations.append("seconds")
    output["budget_status"] = "within_limit" if not violations else "exceeded"
    output["budget_violations"] = violations
    return output


def _worker_probe_state() -> tuple[dict[str, Any], list[str]]:
    settings = _settings()
    environment = str(getattr(settings, "env", "development") or "development").lower()
    worker_url = str(getattr(settings, "video_analysis_worker_url", "") or "").strip()
    worker_token = str(getattr(settings, "video_analysis_worker_token", "") or "").strip()
    drift: list[str] = []
    productionish = environment in {"production", "staging"}
    if not worker_url:
        if productionish:
            drift.append("worker_not_configured")
        return {
            "configured": False,
            "reachable": False,
            "authenticated": False,
            "verified": False,
            "transport": None,
            "detail": "worker_not_configured",
        }, drift
    try:
        validate_worker_transport(
            environment=environment,
            worker_url=worker_url,
            worker_token=worker_token,
        )
    except ValueError as exc:
        message = str(exc).lower()
        if "https" in message:
            drift.append("worker_requires_https")
        elif "token" in message:
            drift.append("worker_token_missing")
        else:
            drift.append("worker_url_invalid")
    return {
        "configured": True,
        "reachable": None,
        # Presence is not authentication verification; the live probe owns
        # the stronger verified=true state.
        "authenticated": bool(worker_token),
        "verified": False,
        "transport": worker_url.split(":", 1)[0].lower() if ":" in worker_url else None,
        "detail": drift[0] if drift else "not_probed",
    }, drift


def get_runtime_probe() -> dict[str, Any]:
    """Return a non-secret snapshot of config drift and provider readiness."""
    settings = _settings()
    worker, drift = _worker_probe_state()
    environment = str(getattr(settings, "env", "development") or "development").lower()
    webhook_map = getattr(settings, "SITE_REBUILD_WEBHOOK_MAP", {}) or {}
    webhook_secret = str(getattr(settings, "site_rebuild_webhook_secret", "") or "").strip()
    if environment in {"production", "staging"} and webhook_map and not webhook_secret:
        drift.append("webhook_secret_missing")

    provider_keys = {
        "local": bool(getattr(settings, "video_analysis_worker_url", "")),
        "agy_cli": bool(os.getenv("AGY_API_KEY") or os.getenv("AGY_API_TOKEN")),
        "gemini": bool(os.getenv("GEMINI_API_KEY")),
        "openai": bool(getattr(settings, "openai_api_key", "")),
        "anthropic": bool(getattr(settings, "anthropic_api_key", "")),
        "deepl": bool(os.getenv("DEEPL_API_KEY")),
    }
    providers = {
        name: ProviderRuntimeState(
            provider=name,
            configured=configured,
            reachable=None,
            authenticated=configured,
            verified=False,
            used=False,
            detail="configured" if configured else "not_configured",
        ).safe_dict()
        for name, configured in provider_keys.items()
    }
    if environment in {"production", "staging"} and not worker["configured"]:
        drift.append("worker_not_configured")
    return {
        "ready": not drift,
        "environment": environment,
        "worker": worker,
        "providers": providers,
        "config_drift": list(dict.fromkeys(drift)),
        "budget_scope": "process",
        "budgets": {
            "max_concurrent_jobs": _budget_limits()[0],
            "max_frames": _budget_limits()[1],
            "max_chars": _budget_limits()[2],
            "max_seconds": _budget_limits()[3],
        },
        "checked_at": datetime.now(UTC).isoformat(),
    }


async def check_worker_readiness() -> dict[str, Any]:
    """Perform a short, body-discarding health check for the analysis worker."""
    snapshot = get_runtime_probe()
    worker = snapshot["worker"]
    drift = snapshot["config_drift"]
    if drift:
        return {"status": "fail", "code": drift[0], "snapshot": snapshot}
    if not worker["configured"]:
        return {
            "status": "skipped" if snapshot["environment"] not in {"production", "staging"} else "fail",
            "code": "worker_not_configured",
            "snapshot": snapshot,
        }
    base_url = str(getattr(_settings(), "video_analysis_worker_url", "") or "").rstrip("/")
    worker_token = str(getattr(_settings(), "video_analysis_worker_token", "") or "").strip()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(2.0, connect=1.0)) as client:
            response = await client.get(
                f"{base_url}/healthz",
                headers={"x-worker-token": worker_token},
            )
        if response.status_code != 200:
            return {"status": "fail", "code": "worker_http_error", "snapshot": snapshot}
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict) or body.get("ok") is not True:
            return {"status": "fail", "code": "worker_unhealthy", "snapshot": snapshot}
        snapshot["worker"] = {
            **worker,
            "reachable": True,
            "verified": True,
            "detail": "healthz_ok",
        }
        return {"status": "ok", "code": "ok", "snapshot": snapshot}
    except (httpx.HTTPError, OSError, asyncio.TimeoutError):
        return {"status": "fail", "code": "worker_unreachable", "snapshot": snapshot}
