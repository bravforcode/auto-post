"""HTTP boundary between Auto-Post control plane and the local heavy worker."""
from __future__ import annotations

import asyncio
from typing import Any
import httpx

from backend.video_analysis.schemas import normalize_worker_result
from backend.video_analysis.policy import validate_public_source_url, validate_worker_transport


class WorkerUnavailable(RuntimeError):
    """The separate media worker is not configured or did not answer."""


def _settings():
    from backend.app.config import get_settings

    return get_settings()


def _base_url() -> str:
    value = str(getattr(_settings(), "video_analysis_worker_url", "") or "").strip().rstrip("/")
    if not value:
        raise WorkerUnavailable("VIDEO_ANALYSIS_WORKER_URL is not configured")
    current = _settings()
    try:
        validate_worker_transport(
            environment=str(getattr(current, "env", "development")),
            worker_url=value,
            worker_token=str(getattr(current, "video_analysis_worker_token", "") or ""),
        )
    except ValueError as exc:
        raise WorkerUnavailable(
            f"worker transport validation failed: {type(exc).__name__}"
        ) from exc
    return value


def _headers() -> dict[str, str]:
    token = str(getattr(_settings(), "video_analysis_worker_token", "") or "").strip()
    return {"x-worker-token": token} if token else {}


async def run_analysis(job: Any) -> tuple[dict[str, Any], str | None]:
    base_url = _base_url()
    try:
        await asyncio.wait_for(
            asyncio.to_thread(validate_public_source_url, job.source_url, resolve=True),
            timeout=5,
        )
    except (OSError, TimeoutError, ValueError):
        raise WorkerUnavailable("source URL network validation failed") from None
    timeout = float(getattr(_settings(), "video_analysis_timeout_sec", 900) or 900)
    body = {
        "job_id": job.id,
        "idempotency_key": getattr(job, "idempotency_key", None) or job.id,
        "url": job.source_url,
        "mode": job.mode,
        "options": {
            **(job.options or {}),
            "allow_cloud_media": bool(job.allow_cloud_media),
            "allow_transcript_egress": bool((job.options or {}).get("allow_transcript_egress", False)),
            "save_media": bool(job.save_media),
        },
    }
    try:
        headers = _headers()
        headers["idempotency-key"] = str(getattr(job, "idempotency_key", None) or job.id)
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10)) as client:
            response = await client.post(f"{base_url}/v1/analyze", json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise WorkerUnavailable(f"video analysis worker request failed: {type(exc).__name__}") from exc
    if response.status_code in {401, 403}:
        raise WorkerUnavailable("video analysis worker authentication failed")
    if response.status_code >= 400:
        # The worker response can contain upstream diagnostics, URLs, or
        # accidentally echoed credentials. Persist only the stable status;
        # the server log has the request correlation context if needed.
        raise WorkerUnavailable(f"video analysis worker returned HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise WorkerUnavailable("video analysis worker returned non-JSON output") from exc
    if not payload.get("ok"):
        raise WorkerUnavailable("worker reported failure")
    analysis = normalize_worker_result(
        payload.get("analysis"),
        job_id=job.id,
        source_url=job.source_url,
        mode=job.mode,
        allow_cloud_media=bool(job.allow_cloud_media),
        save_media=bool(job.save_media),
        allow_transcript_egress=bool((job.options or {}).get("allow_transcript_egress", False)),
        worker_id=payload.get("worker_id"),
    )
    return analysis, payload.get("worker_id")


async def probe_provider(provider: str) -> dict[str, Any]:
    base_url = _base_url()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as client:
            response = await client.post(
                f"{base_url}/v1/probe",
                json={"provider": provider, "confirm_live": True, "include_media": False},
                headers=_headers(),
            )
    except httpx.HTTPError as exc:
        raise WorkerUnavailable(f"provider probe request failed: {type(exc).__name__}") from exc
    if response.status_code >= 400:
        raise WorkerUnavailable(f"provider probe returned HTTP {response.status_code}")
    payload = response.json()
    raw = payload.get("raw") if isinstance(payload.get("raw"), dict) else {}
    safe_raw = {
        key: value
        for key, value in raw.items()
        if str(key).lower() in {"status", "provider", "configured", "verified", "media_uploaded"}
        and isinstance(value, (str, bool, int, float, type(None)))
    }
    return {
        "status": payload.get("status", "unknown"),
        "provider": payload.get("provider", provider),
        "configured": payload.get("configured"),
        "verified": payload.get("verified") is True,
        "detail": "provider probe completed" if payload.get("detail") else None,
        "raw": safe_raw,
    }
