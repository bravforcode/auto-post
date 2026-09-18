"""Celery tasks for the content engine pipeline."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from backend.app.config import get_settings, is_multi_tenant_mode, settings
from backend.app.audit import write_audit_log
from backend.app.database import AsyncSessionLocal
from backend.app.metrics import metrics
from backend.app.tenant import TenantContextError, require_task_tenant
from backend.models.content_engine import ContentArticle, ContentKeyword
from backend.content_engine_service import (
    compute_content_hash,
    generate_full_article,
    generate_keyword_batch,
    redact_exception_detail,
    safe_exception_summary,
    sanitized_retry_exception,
    sanitized_task_exception,
    sanitize_persisted_error,
    sanitize_receipt_id,
)
from backend.app.tasks.base import execute_managed_async_task
from backend.app.tasks.celery_app import celery_app
from backend.app.tasks.queues import DEFAULT_QUEUE
from backend.video_analysis.policy import publish_blockers
from backend.video_analysis.schemas import validate_video_analysis_contract
from backend.services.publish_attempts import (
    begin_publish_attempt,
    classify_provider_outcome,
    finish_publish_attempt,
)

logger = logging.getLogger(__name__)


def _safe_publish_error(result: Any) -> str:
    """Collapse provider failures to a bounded, non-sensitive summary."""
    if not isinstance(result, dict):
        return "provider rejected (unknown)"
    category = str(result.get("category") or "unknown").lower()
    if category not in {"ok", "auth", "rate", "retry", "input", "unknown"}:
        category = "unknown"
    status = result.get("http_status")
    if isinstance(status, int) and 100 <= status <= 599:
        if category == "unknown":
            category = {
                401: "auth",
                403: "auth",
                429: "rate",
            }.get(status, "retry" if status >= 500 else "input")
        return f"provider rejected ({category}, HTTP {status})"
    if result.get("reason") == "META_PAGE_TOKEN not set":
        return "provider not configured"
    return f"provider rejected ({category})"


def _safe_publish_result(result: Any) -> dict[str, Any]:
    """Return only bounded provider outcome fields for task-result storage."""
    if not isinstance(result, dict):
        return {"ok": False, "category": "unknown"}
    if not result:
        return {}
    category = str(result.get("category") or "unknown").lower()
    if category not in {"ok", "auth", "rate", "retry", "input", "unknown"}:
        category = "unknown"
    safe: dict[str, Any] = {"ok": bool(result.get("ok")), "category": category}
    status = result.get("http_status")
    if isinstance(status, int) and 100 <= status <= 599:
        safe["http_status"] = status
    response = result.get("response")
    candidates = [result.get("id"), result.get("publish_id"), result.get("video_id")]
    if isinstance(response, dict):
        candidates.extend([response.get("id"), response.get("publish_id"), response.get("video_id")])
    data = result.get("data")
    if isinstance(data, dict):
        candidates.extend([data.get("id"), data.get("publish_id"), data.get("video_id")])
    external_id = None
    had_untrusted_receipt = False
    for candidate in candidates:
        if candidate is None or isinstance(candidate, bool):
            continue
        if isinstance(candidate, (str, int)) and str(candidate).strip():
            had_untrusted_receipt = True
        safe_id = sanitize_receipt_id(candidate, max_length=100)
        if safe_id is not None:
            external_id = safe_id
            break
    if external_id is not None:
        safe["ok"] = True
        safe["external_id"] = external_id
    elif had_untrusted_receipt:
        safe["ok"] = False
        safe["category"] = "input"
    return safe


def _validated_provider_id(value: Any, *, provider: str) -> str | None:
    """Validate a receipt before it can reach a model column or result."""
    safe_id = sanitize_receipt_id(value, max_length=100)
    if value is not None and safe_id is None:
        logger.warning(
            "provider receipt rejected provider=%s category=invalid_receipt",
            provider,
        )
    return safe_id


# =============================================================================
# Tenant isolation guard
# =============================================================================
def _system_tenant_id() -> str | None:
    """Return the tenant_id this Celery worker is acting on behalf of.

    For now, derived from settings.default_tenant_id (env
    DEFAULT_TENANT_ID) — when you wire the per-tenant worker pool,
    set that env on each worker so its tasks see only its own rows.
    """
    current = get_settings()
    return getattr(current, "default_tenant_id", None) or None


def _resolve_content_task_tenant(
    tenant_id: str | None,
    *,
    allow_system_tenant: bool = False,
) -> str | None:
    """Resolve task context without silently defaulting caller jobs.

    Caller-originated tasks always need their serialized tenant whenever
    tenant isolation is enabled, including the deprecated
    ``ENABLE_TENANT_SCOPING=true`` compatibility mode. Only an explicitly
    system-owned seed/maintenance entry point may opt into
    ``DEFAULT_TENANT_ID``; that setting is still required and validated.
    """
    current = get_settings()
    if not is_multi_tenant_mode(current):
        return None
    if tenant_id is not None:
        return require_task_tenant(tenant_id)
    if allow_system_tenant:
        return require_task_tenant(_system_tenant_id())
    raise TenantContextError(
        "tenant context required for caller content task; "
        "DEFAULT_TENANT_ID is reserved for explicit system maintenance"
    )


def _enforce_tenant_access(
    row,
    op: str,
    tenant_id: str | None = None,
) -> None:
    """Raise PermissionError if `row.tenant_id` differs from the worker's
    tenant. Single-tenant mode remains a pass-through for legacy rows.
    Multi-tenant mode requires a tenant-bound worker and tenant-bearing row;
    missing context or an un-tenanted row fails closed."""
    current = get_settings()
    if not is_multi_tenant_mode(current):
        return
    row_tid = getattr(row, "tenant_id", None)
    # This guard is for caller-bound work. System maintenance must resolve its
    # configured tenant explicitly at its entry point; this helper must never
    # turn a missing caller tenant into DEFAULT_TENANT_ID.
    expected_tid = _resolve_content_task_tenant(tenant_id)
    if not isinstance(row_tid, str) or not row_tid.strip():
        raise PermissionError(
            f"tenant isolation: cannot {op} row (row.tenant_id="
            f"{row_tid!r}, task.tenant_id={expected_tid!r}). "
            "TENANT_MODE=multi requires both sides to declare a tenant."
        )
    row_tid = row_tid.strip()
    if row_tid != expected_tid:
        raise PermissionError(
            f"tenant isolation: refused to {op} row in tenant={row_tid!r} "
            f"(task tenant is {expected_tid!r})"
        )


# =============================================================================
# Async helpers (run inside DB session)
# =============================================================================
async def _generate_article(
    keyword_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Fetch keyword, generate article with AI, save as draft.
    
    Guards:
    - Redis distributed lock: prevents duplicate generation across workers
    - pgvector semantic duplicate check: skips if near-identical article exists
    - Status flow: pending → processing → draft (success) | failed (error)
    - Multi-tenant isolation: the caller tenant is required in explicit
      ``TENANT_MODE=multi`` and is included in the keyword predicate.
    """
    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    current = get_settings()

    # ── Redis Lock: prevent duplicate generation across Celery workers ──────
    _redis = None
    lock_key = None
    lock_token = None
    try:
        from backend.app.core.redis import redis_client as _redis_factory
        _redis = await _redis_factory.get_client()
        lock_key = f"lock:content:generate:{task_tenant_id or 'single'}:{keyword_id}"
        lock_token = uuid.uuid4().hex  # ownership token — only holder releases the lock
        acquired = await _redis.set(lock_key, lock_token, nx=True, ex=600)  # 10 min TTL
        if not acquired:
            logger.info("Skipping %s — already processing (Redis lock held)", keyword_id)
            return {"status": "skipped", "reason": "already_processing", "keyword_id": keyword_id}
    except Exception as redis_err:
        # Redis unavailable — log and continue without lock (degraded mode)
        logger.warning(
            "Redis lock unavailable for %s: %s — continuing without lock",
            keyword_id,
            redact_exception_detail(redis_err),
        )
        _redis = None
        lock_key = None

    try:
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select

            keyword_query = select(ContentKeyword).where(
                ContentKeyword.id == str(keyword_id)
            )
            if task_tenant_id is not None:
                keyword_query = keyword_query.where(
                    ContentKeyword.tenant_id == task_tenant_id
                )
            kw = (await db.execute(keyword_query)).scalar_one_or_none()
            if kw is None:
                if task_tenant_id is not None:
                    raise PermissionError(
                        "tenant isolation: keyword is not owned by task tenant"
                    )
                raise ValueError(f"Keyword {keyword_id} not found")
            _enforce_tenant_access(kw, "generate", task_tenant_id)

            # ── Bug Fix #3: set 'processing' BEFORE generate, not 'draft' ──
            kw.status = "processing"
            kw.processed_at = datetime.now(UTC)  # Bug Fix #1: was asyncio float
            await db.commit()

            # ── pgvector Duplicate Detection ────────────────────────────────
            if not is_multi_tenant_mode(current):
                try:
                    from backend.app.services.vector_search import is_duplicate_article
                    is_dup = await is_duplicate_article(kw.keyword, kw.site)
                    if is_dup:
                        kw.status = "archived"
                        kw.error_message = "Semantic duplicate detected via pgvector"
                        await db.commit()
                        logger.info("Skipping duplicate keyword: %s (site=%s)", kw.keyword, kw.site)
                        return {"status": "skipped", "reason": "duplicate", "keyword_id": keyword_id}
                except ImportError:
                    logger.debug("vector_search service not available — skipping duplicate check")
                except Exception as dup_err:
                    logger.warning(
                        "Duplicate check failed (non-fatal): %s",
                        redact_exception_detail(dup_err),
                    )

            # ── AI Generation ────────────────────────────────────────────────
            try:
                article_data = await generate_full_article(
                    keyword=kw.keyword,
                    site=kw.site,
                    language=kw.language,
                    content_type=kw.content_type or "article",
                    tenant_id=task_tenant_id,
                )
            except Exception as exc:
                kw.status = "failed"
                kw.error_message = sanitize_persisted_error(
                    exc,
                    default_code="generation_failed",
                )
                kw.retry_count += 1
                await db.commit()
                logger.warning(
                    "content generation failed keyword_id=%s code=%s detail=%s",
                    keyword_id,
                    kw.error_message,
                    redact_exception_detail(exc),
                )
                raise

            # ── Persist Draft Article ────────────────────────────────────────
            # Stamp the article's tenant_id from the worker binding when
            # scoping is on. Without this, a freshly-generated article is
            # visible to every other tenant's worker (the worker checks
            # the keyword's tenant on the way in, but the resulting row
            # itself wouldn't carry the claim). Keep the existing
            # scope_insert path for callers that go through the API and
            # arrive with a Principal — this branch is the system/worker
            # side and uses the worker binding.
            article = ContentArticle(
                site=kw.site,
                slug=article_data["slug"],
                title=article_data["title"],
                title_th=article_data.get("title_th"),
                language=kw.language,
                content_type=kw.content_type or "article",
                meta_title=article_data.get("meta_title"),
                meta_description=article_data.get("meta_description"),
                target_keyword=kw.keyword,
                secondary_keywords=article_data.get("lsi_keywords", []),
                schema_type=article_data.get("schema_type", "Article"),
                body=article_data["content"],
                word_count=article_data.get("word_count"),
                affiliate_programs_used=article_data.get("affiliate_programs_used", []),
                status="draft",
                content_hash=compute_content_hash(article_data["content"]),
                generation_model="auto",
                generation_tokens=article_data.get("generation_tokens"),
            )
            if task_tenant_id is not None:
                article.tenant_id = task_tenant_id
            elif getattr(kw, "tenant_id", None):
                article.tenant_id = kw.tenant_id
            db.add(article)
            await db.flush()

            # Bug Fix #3 (cont.): only set 'draft' AFTER successful generation
            kw.article_id = article.id
            kw.status = "draft"
            kw.error_message = None
            await db.commit()

            logger.info(
                "Article draft generated: %s (%s words) for site=%s",
                article.title,
                article.word_count,
                article.site,
            )

            return {
                "status": "draft_created",
                "keyword_id": keyword_id,
                "article_id": str(article.id),
                "title": article.title,
                "word_count": article.word_count,
                # Surface the tenant for downstream observability (and
                # so callers can confirm what they got back when the
                # worker is bound to a non-default tenant).
                "tenant_id": getattr(article, "tenant_id", None),
            }
    finally:
        # Release the lock only if we still own it — atomic Lua compare-and-delete
        # (GET+DEL two-step had a race window when the TTL expired mid-check)
        if _redis and lock_key and lock_token:
            try:
                await _redis.eval(
                    "if redis.call('get', KEYS[1]) == ARGV[1] then "
                    "return redis.call('del', KEYS[1]) else return 0 end",
                    1, lock_key, lock_token,
                )
            except Exception:
                pass


async def _publish_article(
    article_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Mark article as published and trigger external site rebuild."""
    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    async with AsyncSessionLocal() as db:
        from sqlalchemy import select

        article_query = select(ContentArticle).where(
            ContentArticle.id == str(article_id)
        )
        if task_tenant_id is not None:
            article_query = article_query.where(
                ContentArticle.tenant_id == task_tenant_id
            )
        article = (await db.execute(article_query)).scalar_one_or_none()
        if article is None:
            if task_tenant_id is not None:
                raise PermissionError(
                    "tenant isolation: article is not owned by task tenant"
                )
            raise ValueError(f"Article {article_id} not found")
        _enforce_tenant_access(article, "publish", task_tenant_id)

        if article.status not in ("approved", "published"):
            raise ValueError(f"Cannot publish article in status '{article.status}'")

        article.status = "published"
        from datetime import UTC, datetime
        article.published_at = datetime.now(UTC)

        # Update linked keyword
        if article.target_keyword:
            linked_query = select(ContentKeyword).where(
                ContentKeyword.keyword == article.target_keyword,
                ContentKeyword.site == article.site,
            )
            linked_tenant_id = task_tenant_id or getattr(article, "tenant_id", None)
            if linked_tenant_id is not None:
                linked_query = linked_query.where(
                    ContentKeyword.tenant_id == linked_tenant_id
                )
            result = await db.execute(linked_query)
            linked_kw = result.scalar_one_or_none()
            if linked_kw:
                linked_kw.status = "published"
                linked_kw.published_at = article.published_at
                linked_kw.article_url = article.published_url

        await db.commit()

        # ── Trigger static site rebuild via configured webhook ────────────────
        # When SITE_REBUILD_WEBHOOK_SECRET is set we also send an
        # X-Rebuild-Signature header (HMAC-SHA256 of the body) so the
        # receiver can reject unsigned calls — anyone scraping the URL
        # otherwise gets a free "rebuild my site" button.
        await _fire_rebuild_webhook(article_id=article_id, site=article.site)


def _sign_rebuild_body(secret: str, body: bytes) -> str:
    """HMAC-SHA256 of *body* with *secret*, returned as a hex digest.

    Extracted so tests can verify signing behaviour without firing HTTP.
    """
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


async def _fire_rebuild_webhook(article_id: str, site: str) -> None:
    """Fire the configured rebuild webhook for *site*, signed if a secret
    is configured. Best-effort: failures are logged but never raised —
    a failed webhook must not block an already-committed publish.
    """
    # Lazy settings read so test monkeypatching of `cfg.settings` (which
    # rebinds the attribute but not the module-level `settings` name)
    # actually takes effect.
    from backend.app.config import settings as _s
    target_webhook = _s.SITE_REBUILD_WEBHOOK_MAP.get(site)
    if not target_webhook:
        logger.debug(
            "No rebuild webhook configured for site=%s (set SITE_REBUILD_WEBHOOKS)",
            site,
        )
        return
    body = json.dumps(
        {"event": "rebuild", "site": site, "article_id": article_id},
        separators=(",", ":"),
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    secret = _s.site_rebuild_webhook_secret
    if secret:
        sig = _sign_rebuild_body(secret, body)
        headers["X-Rebuild-Signature"] = f"sha256={sig}"
    else:
        logger.warning(
            "Firing UNSIGNED rebuild webhook to %s for site=%s. "
            "Set SITE_REBUILD_WEBHOOK_SECRET to enable HMAC verification.",
            target_webhook,
            site,
        )
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                target_webhook,
                timeout=5.0,
                content=body,
                headers=headers,
            )
            logger.info("Rebuild webhook fired for %s → %s", site, resp.status_code)
    except Exception as e:
        logger.error(
            "Rebuild webhook failed for %s: %s",
            site,
            redact_exception_detail(e),
        )


async def _seed_keywords(
    site: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Generate and insert keyword templates for a site.

    In multi-tenant mode the explicit tenant is used for user-scoped seeds;
    system maintenance may use the configured ``DEFAULT_TENANT_ID``. Dedup
    and new rows use that same tenant predicate/value.
    """
    task_tenant_id = _resolve_content_task_tenant(
        tenant_id,
        allow_system_tenant=True,
    )
    keywords = generate_keyword_batch(site)
    if not keywords:
        return {"status": "no_keywords", "site": site, "count": 0}

    async with AsyncSessionLocal() as db:
        from sqlalchemy import select
        existing_query = select(ContentKeyword.keyword, ContentKeyword.site).where(
            ContentKeyword.site == site
        )
        if task_tenant_id is not None:
            existing_query = existing_query.where(
                ContentKeyword.tenant_id == task_tenant_id
            )
        existing_q = await db.execute(existing_query)
        existing = {(k.lower(), s) for k, s in existing_q.all()}

        added = 0
        for kw_data in keywords:
            key = (kw_data["keyword"].lower(), kw_data["site"])
            if key in existing:
                continue
            kw = ContentKeyword(
                keyword=kw_data["keyword"],
                site=kw_data["site"],
                language=kw_data.get("language", "en"),
                content_type=kw_data.get("content_type", "article"),
                priority=kw_data.get("priority", 5),
                status="pending",
                tenant_id=task_tenant_id,
            )
            db.add(kw)
            added += 1

        await db.commit()

    logger.info("Seeded %d new keywords for site=%s", added, site)
    return {"status": "seeded", "site": site, "count": added}


# =============================================================================
# Celery task definitions
# =============================================================================
@celery_app.task(
    name="tasks.content_engine.generate_article",
    queue=DEFAULT_QUEUE,
    bind=True,
    max_retries=3,
    default_retry_delay=120,
)
def generate_article_task(
    self,
    keyword_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Queue an AI article generation from a keyword."""
    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    try:
        result = execute_managed_async_task(
            task_name="content_engine.generate_article",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _generate_article(
                keyword_id,
                tenant_id=task_tenant_id,
            ),
        )
        metrics.publish_tasks_total.inc(task="generate_article", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="generate_article", outcome="error")
        logger.warning(
            "Article generation failed for %s: %s",
            keyword_id,
            redact_exception_detail(exc),
        )
        raise self.retry(
            exc=sanitized_retry_exception(exc, default_code="generation_failed"),
            countdown=60 * (self.request.retries + 1),
            args=(),
            kwargs={"keyword_id": keyword_id, "tenant_id": task_tenant_id},
        ) from None


@celery_app.task(
    name="tasks.content_engine.publish_article",
    queue=DEFAULT_QUEUE,
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def publish_article_task(
    self,
    article_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Publish an approved article and trigger site rebuild."""
    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    try:
        result = execute_managed_async_task(
            task_name="content_engine.publish_article",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _publish_article(
                article_id,
                tenant_id=task_tenant_id,
            ),
        )
        metrics.publish_tasks_total.inc(task="publish_article", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="publish_article", outcome="error")
        logger.warning(
            "Article publish failed for %s: %s",
            article_id,
            redact_exception_detail(exc),
        )
        raise self.retry(
            exc=sanitized_retry_exception(exc, default_code="publish_failed"),
            countdown=60,
            args=(),
            kwargs={"article_id": article_id, "tenant_id": task_tenant_id},
        ) from None


@celery_app.task(
    name="tasks.content_engine.seed_keywords",
    queue=DEFAULT_QUEUE,
)
def seed_keywords_task(
    site: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Batch seed keyword templates for a site."""
    task_tenant_id = _resolve_content_task_tenant(
        tenant_id,
        allow_system_tenant=True,
    )
    try:
        result = execute_managed_async_task(
            task_name="content_engine.seed_keywords",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _seed_keywords(
                site,
                tenant_id=task_tenant_id,
            ),
        )
        metrics.publish_tasks_total.inc(task="seed_keywords", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="seed_keywords", outcome="error")
        logger.warning(
            "Seed keywords failed for %s: %s",
            site,
            redact_exception_detail(exc),
        )
        raise sanitized_task_exception(exc, default_code="generation_failed") from None


# =============================================================================
# Social / Reels publish tasks (spec §2.4 Auto-Publish Engine — new)
# =============================================================================
async def _publish_social(
    post_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """social_posts: approved -> published via meta_poster.post_to_page (FB) or
    queued-for-manual (tiktok — no TikTok API creds in this build)."""
    from sqlalchemy import select

    from backend.models.social import SocialPost
    from backend.models.video_analysis import VideoAnalysisJob

    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    async with AsyncSessionLocal() as session:
        post_query = select(SocialPost).where(SocialPost.id == str(post_id))
        if task_tenant_id is not None:
            post_query = post_query.where(SocialPost.tenant_id == task_tenant_id)
        row = (await session.execute(post_query)).scalar_one_or_none()
        if row is None:
            if task_tenant_id is not None:
                raise PermissionError(
                    "tenant isolation: social post is not owned by task tenant"
                )
            return {"status": "error", "reason": "social_post not found"}
        _enforce_tenant_access(row, "publish_social", task_tenant_id)
        row.meta_post_id = _validated_provider_id(
            row.meta_post_id,
            provider="facebook",
        )
        if row.status not in {"approved", "failed", "publishing"}:
            raise ValueError(f"SocialPost must be approved before publishing (current: '{row.status}')")
        if row.analysis_job_id:
            analysis_query = select(VideoAnalysisJob).where(
                VideoAnalysisJob.id == str(row.analysis_job_id)
            )
            if task_tenant_id is not None:
                analysis_query = analysis_query.where(
                    VideoAnalysisJob.tenant_id == task_tenant_id
                )
            analysis_job = (await session.execute(analysis_query)).scalar_one_or_none()
            if analysis_job is None or not analysis_job.result:
                raise ValueError("Video analysis readiness blocked: analysis_result_unavailable")
            _enforce_tenant_access(
                analysis_job,
                "publish_social_analysis",
                task_tenant_id,
            )
            try:
                validate_video_analysis_contract(analysis_job.result)
            except Exception as exc:
                raise ValueError("Video analysis readiness blocked: analysis_contract_invalid") from exc
            blockers = publish_blockers(
                analysis_job.result,
                analysis_job.options or {},
                analysis_review_status=analysis_job.analysis_review_status,
                cleanup_status=analysis_job.cleanup_status,
                expected_result_hash=row.analysis_result_hash,
            )
            if not row.analysis_result_hash:
                blockers.append("analysis_snapshot_missing")
            if blockers:
                for reason in dict.fromkeys(blockers):
                    metrics.video_analysis_blocked_publishes_total.inc(reason=reason)
                raise ValueError(
                    "Video analysis readiness blocked: "
                    + ", ".join(dict.fromkeys(blockers))
                )
        attempt = await begin_publish_attempt(
            "social_post",
            str(row.id),
            row.channel,
            db=session,
        )
        if not attempt.started:
            return {"status": row.status, "idempotent": True, "attempt_status": attempt.status}
        previous_status = row.status
        row.status = "publishing"
        await session.commit()
        if row.channel == "facebook":
            from automation.meta_poster import post_to_page

            try:
                result = post_to_page(row.body)
                safe_result = _safe_publish_result(result)
                if result.get("ok"):
                    resp = result.get("response") or {}
                    provider_id = _validated_provider_id(
                        resp.get("id"),
                        provider="facebook",
                    )
                    if provider_id is None:
                        row.status = "manual_required"
                        row.error_message = "provider receipt rejected"
                        await finish_publish_attempt(
                            attempt.attempt_id,
                            status="manual_required",
                            db=session,
                            error_code="INVALID_EXTERNAL_ID",
                            error_message=row.error_message,
                            response_metadata={"ok": False, "category": "input"},
                        )
                    else:
                        row.status = "published"
                        row.published_at = datetime.now(UTC)
                        row.meta_post_id = provider_id
                        await finish_publish_attempt(
                            attempt.attempt_id,
                            status="succeeded",
                            db=session,
                            external_id=provider_id,
                            response_metadata={"ok": True, "external_id": provider_id},
                        )
                else:
                    row.status = "failed"
                    row.error_message = _safe_publish_error(result)
                    await finish_publish_attempt(
                        attempt.attempt_id,
                        status="failed",
                        db=session,
                        error_code="PROVIDER_REJECTED",
                        error_message=row.error_message,
                        response_metadata={"ok": False},
                    )
                write_audit_log(
                    session,
                    tenant_id=task_tenant_id,
                    entity_type="social_post", entity_id=str(row.id),
                    action="publish", from_status=previous_status,
                    to_status=row.status, actor_email="celery:publish_social_task",
                    review_notes=(row.error_message or "")[:400] or None,
                    entity=row,
                )
                await session.commit()
                return {"status": row.status, "result": safe_result}
            except Exception as exc:
                row.status = "published" if row.meta_post_id else "failed"
                row.error_message = safe_exception_summary(
                    exc,
                    default_code="provider_rejected",
                )
                await finish_publish_attempt(
                    attempt.attempt_id,
                    status="partial" if row.meta_post_id else "failed",
                    db=session,
                    external_id=row.meta_post_id,
                    error_code="PARTIAL_PROVIDER_SUCCESS" if row.meta_post_id else "PROVIDER_EXCEPTION",
                    error_message=row.error_message,
                )
                write_audit_log(
                    session,
                    tenant_id=task_tenant_id,
                    entity_type="social_post", entity_id=str(row.id),
                    action="publish", from_status=previous_status,
                    to_status=row.status, actor_email="celery:publish_social_task",
                    review_notes=row.error_message[:400],
                    entity=row,
                )
                await session.commit()
                raise
        # tiktok: Content Posting API is VIDEO-only — a text script has nothing
        # to upload. Video clips go through reels_queue/_publish_reel instead.
        row.error_message = (
            "TikTok has no text-post API; publish this script manually or attach "
            "a video via reels_queue"
        )
        row.status = "manual_required"
        await finish_publish_attempt(
            attempt.attempt_id,
            status="manual_required",
            db=session,
            error_code="TEXT_POST_UNSUPPORTED",
            error_message=row.error_message,
        )
        write_audit_log(
            session,
            tenant_id=task_tenant_id,
            entity_type="social_post", entity_id=str(row.id),
            action="publish", from_status=previous_status,
            to_status=row.status, actor_email="celery:publish_social_task",
            review_notes=row.error_message[:400],
            entity=row,
        )
        await session.commit()
        return {"status": "manual_required", "channel": "tiktok"}


def _confine_clip_path(raw: str) -> Path:
    """Constrain uploads to clips/, or the stricter pilot asset mount."""
    from backend.app.config import get_settings

    if get_settings().pilot_mode:
        from backend.app.pilot import allowed_asset_path

        return allowed_asset_path(raw)
    clips_dir = (Path(__file__).resolve().parents[2] / "clips").resolve()
    path = Path(raw)
    candidate = (clips_dir / path.name) if not path.is_absolute() else path.resolve()
    if not candidate.is_relative_to(clips_dir):
        raise ValueError(f"clip_path escapes clips/ dir: {raw!r}")
    return candidate


async def _publish_reel(
    reel_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Publish a reel, with a YouTube-only fail-closed path for pilot assets."""
    from backend.app.config import get_settings
    from sqlalchemy import select

    from backend.models.social import ReelQueueItem
    from backend.models.video_analysis import VideoAnalysisJob
    from backend.services.media_service import upload_to_r2

    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    async with AsyncSessionLocal() as session:
        reel_query = select(ReelQueueItem).where(ReelQueueItem.id == str(reel_id))
        if task_tenant_id is not None:
            reel_query = reel_query.where(ReelQueueItem.tenant_id == task_tenant_id)
        row = (await session.execute(reel_query)).scalar_one_or_none()
        if row is None:
            if task_tenant_id is not None:
                raise PermissionError(
                    "tenant isolation: reel is not owned by task tenant"
                )
            return {"status": "error", "reason": "reel not found"}
        _enforce_tenant_access(row, "publish_reel", task_tenant_id)
        invalid_provider_receipt = False
        for field, provider in (
            ("ig_media_id", "instagram"),
            ("fb_reel_id", "facebook"),
            ("tiktok_publish_id", "tiktok"),
            ("youtube_video_id", "youtube"),
        ):
            raw_provider_id = getattr(row, field)
            safe_provider_id = _validated_provider_id(
                raw_provider_id,
                provider=provider,
            )
            if raw_provider_id is not None and safe_provider_id is None:
                invalid_provider_receipt = True
            setattr(
                row,
                field,
                safe_provider_id,
            )
        settings_now = get_settings()
        is_pilot = bool(settings_now.pilot_mode)
        pilot_record = None
        previous_status = row.status

        if is_pilot:
            # A pilot cannot publish an arbitrary pending/failed reel.  Only
            # the scheduler-created, explicitly approved record is eligible.
            if row.status != "ready":
                raise ValueError(
                    f"Pilot reel must be approved ('ready') before publishing (current: {row.status!r})"
                )
            from backend.app.pilot import ensure_publish_allowed

            pilot_record = await ensure_publish_allowed(
                session,
                str(row.id),
                row.clip_path,
                tenant_id=task_tenant_id,
            )
        elif row.status not in ("pending", "ready", "partial", "failed"):
            # Existing non-pilot retry semantics remain backwards-compatible.
            raise ValueError(f"Reel not publishable (current: '{row.status}')")

        if row.analysis_job_id:
            analysis_query = select(VideoAnalysisJob).where(
                VideoAnalysisJob.id == str(row.analysis_job_id)
            )
            if task_tenant_id is not None:
                analysis_query = analysis_query.where(
                    VideoAnalysisJob.tenant_id == task_tenant_id
                )
            analysis_job = (await session.execute(analysis_query)).scalar_one_or_none()
            if analysis_job is None or not analysis_job.result:
                raise ValueError("Video analysis readiness blocked: analysis_result_unavailable")
            _enforce_tenant_access(
                analysis_job,
                "publish_reel_analysis",
                task_tenant_id,
            )
            try:
                validate_video_analysis_contract(analysis_job.result)
            except Exception as exc:
                raise ValueError("Video analysis readiness blocked: analysis_contract_invalid") from exc
            blockers = publish_blockers(
                analysis_job.result,
                analysis_job.options or {},
                analysis_review_status=analysis_job.analysis_review_status,
                cleanup_status=analysis_job.cleanup_status,
            )
            if blockers:
                for reason in dict.fromkeys(blockers):
                    metrics.video_analysis_blocked_publishes_total.inc(reason=reason)
                raise ValueError(
                    "Video analysis readiness blocked: "
                    + ", ".join(dict.fromkeys(blockers))
                )

        attempt = await begin_publish_attempt(
            "reel",
            str(row.id),
            "multi",
            db=session,
        )
        if not attempt.started:
            return {"status": row.status, "idempotent": True, "attempt_status": attempt.status}

        try:
            row.status = "uploading"
            await session.commit()
            clip = _confine_clip_path(row.clip_path)
            ig_result: dict[str, Any] = {}
            fb_result: dict[str, Any] = {}
            tt_result: dict[str, Any] = {}
            yt_result: dict[str, Any] = {}

            if is_pilot:
                from backend.app.integrations.youtube import YouTubeClient
                from backend.app.pilot import pilot_description

                # A persisted YouTube id makes a restarted task idempotent;
                # it must never upload a second private copy of the clip.
                stored_video_id = _validated_provider_id(
                    pilot_record.youtube_video_id,
                    provider="youtube",
                )
                if pilot_record.youtube_video_id is not None and stored_video_id is None:
                    invalid_provider_receipt = True
                    pilot_record.youtube_video_id = None
                if pilot_record.status == "published_private" and stored_video_id:
                    row.youtube_video_id = stored_video_id
                    yt_result = {
                        "video_id": stored_video_id,
                        "privacyStatus": "private",
                        "idempotent": True,
                    }
                else:
                    pilot_record.status = "publishing"
                    await session.flush()
                    yt_result = await YouTubeClient().upload_file(
                        clip,
                        title=pilot_record.title,
                        description=pilot_description(row.caption),
                        privacy_status="private",
                    )
                    raw_video_id = yt_result.get("video_id")
                    video_id = _validated_provider_id(
                        raw_video_id,
                        provider="youtube",
                    )
                    if raw_video_id is not None and video_id is None:
                        invalid_provider_receipt = True
                    if video_id is None:
                        raise ValueError("provider receipt rejected")
                    row.youtube_video_id = video_id
                    pilot_record.youtube_video_id = video_id
                    pilot_record.publish_result = json.dumps(
                        _safe_publish_result(yt_result),
                        ensure_ascii=False,
                    )
                    pilot_record.published_at = datetime.now(UTC)
                    pilot_record.status = "published_private"
                    pilot_record.error_message = None
                row.status = "published"
                row.error_message = None
                attempt_status = "succeeded"
            else:
                # R2 is mandatory only for URL-fetching platforms. YouTube can
                # stream bytes directly, which leaves ordinary YouTube-only use
                # cases working without R2.
                url_platforms = bool(
                    os.getenv("IG_USER_ID")
                    or (os.getenv("META_PAGE_TOKEN") and os.getenv("META_PAGE_ID"))
                    or settings.tiktok_access_token
                )
                if row.public_url:
                    public_url: str | None = row.public_url
                elif url_platforms:
                    public_url = upload_to_r2(clip)
                    row.public_url = public_url
                else:
                    public_url = None

                # Skip-if-done semantics prevent duplicate platform posts on a
                # retry after a partial success.
                if os.getenv("IG_USER_ID") and not row.ig_media_id:
                    from backend.agents.social.instagram_agent import InstagramAgent

                    ig_result = await InstagramAgent().post_reel(public_url, row.caption)
                    raw_ig_id = ig_result.get("id")
                    ig_id = _validated_provider_id(
                        raw_ig_id,
                        provider="instagram",
                    )
                    if raw_ig_id is not None and ig_id is None:
                        invalid_provider_receipt = True
                    row.ig_media_id = ig_id
                if os.getenv("META_PAGE_TOKEN") and os.getenv("META_PAGE_ID") and not row.fb_reel_id:
                    async with httpx.AsyncClient(timeout=120) as client:
                        with open(clip, "rb") as handle:
                            response = await client.post(
                                f"https://graph.facebook.com/v23.0/{os.getenv('META_PAGE_ID')}/video_reels",
                                params={"description": row.caption},
                                headers={"Authorization": f"Bearer {os.getenv('META_PAGE_TOKEN')}"},
                                files={"video": handle},
                            )
                    fb_result = response.json()
                    raw_fb_id = fb_result.get("id")
                    fb_id = _validated_provider_id(
                        raw_fb_id,
                        provider="facebook",
                    )
                    if raw_fb_id is not None and fb_id is None:
                        invalid_provider_receipt = True
                    row.fb_reel_id = fb_id
                if settings.tiktok_access_token and not row.tiktok_publish_id:
                    from backend.app.integrations.tiktok import TikTokClient

                    tt_result = await TikTokClient().publish_from_url(public_url, row.caption or "clip")
                    raw_tt_id = tt_result.get("publish_id")
                    tt_id = _validated_provider_id(
                        raw_tt_id,
                        provider="tiktok",
                    )
                    if raw_tt_id is not None and tt_id is None:
                        invalid_provider_receipt = True
                    row.tiktok_publish_id = tt_id
                if settings.youtube_refresh_token and not row.youtube_video_id:
                    from backend.app.integrations.youtube import YouTubeClient

                    client = YouTubeClient()
                    if public_url:
                        yt_result = await client.upload_from_url(
                            public_url, title=(row.caption or "clip")[:100]
                        )
                    else:
                        yt_result = await client.upload_file(clip, title=(row.caption or "clip")[:100])
                    raw_yt_id = yt_result.get("video_id")
                    yt_id = _validated_provider_id(
                        raw_yt_id,
                        provider="youtube",
                    )
                    if raw_yt_id is not None and yt_id is None:
                        invalid_provider_receipt = True
                    row.youtube_video_id = yt_id

                external_ids = [
                    row.ig_media_id,
                    row.fb_reel_id,
                    row.tiktok_publish_id,
                    row.youtube_video_id,
                ]
                if not ig_result and not fb_result and not tt_result and not yt_result:
                    already_done = any(
                        (row.ig_media_id, row.fb_reel_id, row.tiktok_publish_id, row.youtube_video_id)
                    )
                    if already_done:
                        row.status = "published"
                        row.error_message = None
                        attempt_status = classify_provider_outcome(
                            external_ids=external_ids,
                            provider_error=False,
                        )
                    else:
                        row.status = "ready"
                        row.error_message = "no IG/FB/TikTok/YouTube credentials set"
                        attempt_status = "manual_required"
                else:
                    attempt_status = classify_provider_outcome(
                        external_ids=external_ids,
                        provider_error=False,
                    )
                    if attempt_status == "succeeded":
                        row.status = "published"
                        row.error_message = None
                    else:
                        # A provider returned without a durable receipt. Keep
                        # the reel retryable and make the missing receipt
                        # visible instead of claiming it was published.
                        row.status = "ready"
                        row.error_message = "provider returned no external receipt"

            # A valid receipt from another provider cannot turn a run with any
            # rejected receipt into an aggregate success.  Keep valid IDs for
            # safe replay, but fail the durable reel and attempt closed.
            if invalid_provider_receipt:
                row.status = "failed"
                row.error_message = "provider receipt rejected"
                attempt_status = "failed"

            await finish_publish_attempt(
                attempt.attempt_id,
                status=attempt_status,
                db=session,
                external_id=(
                    row.youtube_video_id
                    or row.ig_media_id
                    or row.fb_reel_id
                    or row.tiktok_publish_id
                ),
                response_metadata={
                    "ig": bool(ig_result),
                    "fb": bool(fb_result),
                    "tiktok": bool(tt_result),
                    "youtube": bool(yt_result),
                },
                error_code="INVALID_EXTERNAL_ID" if invalid_provider_receipt else None,
                error_message="provider receipt rejected" if invalid_provider_receipt else None,
            )

            write_audit_log(
                session,
                tenant_id=task_tenant_id,
                entity_type="reel",
                entity_id=str(row.id),
                action="publish",
                from_status=previous_status,
                to_status=row.status,
                actor_email="celery:publish_reel_task",
                review_notes=(row.error_message or "")[:400] or None,
                entity=row,
            )
            await session.commit()
            return {
                "status": row.status,
                "ig": _safe_publish_result(ig_result),
                "fb": _safe_publish_result(fb_result),
                "tiktok": _safe_publish_result(tt_result),
                "youtube": _safe_publish_result(yt_result),
            }
        except Exception as exc:
            if invalid_provider_receipt:
                row.status = "failed"
            else:
                row.status = classify_provider_outcome(
                    external_ids=[
                        row.ig_media_id,
                        row.fb_reel_id,
                        row.tiktok_publish_id,
                        row.youtube_video_id,
                    ],
                    provider_error=True,
                )
            row.error_message = safe_exception_summary(
                exc,
                default_code="provider_rejected",
            )
            await finish_publish_attempt(
                attempt.attempt_id,
                status=(
                    "failed"
                    if invalid_provider_receipt or row.status != "partial"
                    else "partial"
                ),
                db=session,
                external_id=(
                    row.youtube_video_id
                    or row.ig_media_id
                    or row.fb_reel_id
                    or row.tiktok_publish_id
                ),
                error_code="PARTIAL_PROVIDER_SUCCESS" if row.status == "partial" else "PROVIDER_EXCEPTION",
                error_message=row.error_message,
            )
            if is_pilot and pilot_record is not None and not pilot_record.youtube_video_id:
                # Keep the record approved for an explicit, later retry; failed
                # quota/OAuth runs are never blindly retried by Celery.
                row.status = "failed" if invalid_provider_receipt else "ready"
                pilot_record.status = "approved"
                pilot_record.error_message = row.error_message
            await session.commit()
            if is_pilot:
                from backend.app.notifications import send_alert_async

                await send_alert_async(
                    "pilot upload failed",
                    f"reel_id={reel_id} error={row.error_message}",
                )
            raise


@celery_app.task(
    name="tasks.content_engine.publish_social",
    queue=DEFAULT_QUEUE,
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def publish_social_task(
    self,
    post_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Publish an approved social post (spec §2.4)."""
    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    try:
        result = execute_managed_async_task(
            task_name="content_engine.publish_social",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _publish_social(
                post_id,
                tenant_id=task_tenant_id,
            ),
        )
        metrics.publish_tasks_total.inc(task="publish_social", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="publish_social", outcome="error")
        safe_category = safe_exception_summary(exc, default_code="publish_failed")
        logger.warning(
            "Social publish failed for %s category=%s",
            post_id,
            safe_category,
        )
        if "video analysis readiness blocked" in str(exc).lower():
            return {"status": "blocked", "error": "video analysis readiness blocked", "retryable": False}
        raise self.retry(
            exc=sanitized_retry_exception(exc, default_code="publish_failed"),
            countdown=60,
            args=(),
            kwargs={"post_id": post_id, "tenant_id": task_tenant_id},
        ) from None


@celery_app.task(
    name="tasks.content_engine.publish_reel",
    queue=DEFAULT_QUEUE,
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def publish_reel_task(
    self,
    reel_id: str,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Publish a queued reel; quota/OAuth/pilot violations never retry-loop."""
    task_tenant_id = _resolve_content_task_tenant(tenant_id)
    try:
        result = execute_managed_async_task(
            task_name="content_engine.publish_reel",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _publish_reel(
                reel_id,
                tenant_id=task_tenant_id,
            ),
        )
        metrics.publish_tasks_total.inc(task="publish_reel", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="publish_reel", outcome="error")
        safe_category = safe_exception_summary(exc, default_code="publish_failed")
        lower = str(exc).lower()
        non_retryable = any(
            token in lower
            for token in ("invalid_grant", "quota", "dailylimit", "pilot", "privacy_status")
        )
        if non_retryable:
            from backend.app.notifications import send_alert

            logger.error(
                "Reel publish stopped without retry for %s category=%s",
                reel_id,
                safe_category,
            )
            send_alert(
                "YouTube pilot publish stopped",
                f"reel_id={reel_id} error={safe_category}",
            )
            return {
                "status": "failed",
                "error": safe_category,
                "retryable": False,
            }
        logger.warning(
            "Reel publish failed for %s category=%s",
            reel_id,
            safe_category,
        )
        raise self.retry(
            exc=sanitized_retry_exception(exc, default_code="publish_failed"),
            countdown=60,
            args=(),
            kwargs={"reel_id": reel_id, "tenant_id": task_tenant_id},
        ) from None
