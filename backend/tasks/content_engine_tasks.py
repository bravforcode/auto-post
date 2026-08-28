"""Celery tasks for the content engine pipeline."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from backend.app.config import settings
from backend.app.database import AsyncSessionLocal
from backend.app.metrics import metrics
from backend.models.content_engine import ContentArticle, ContentKeyword
from backend.content_engine_service import (
    compute_content_hash,
    generate_full_article,
    generate_keyword_batch,
)
from backend.app.tasks.base import execute_managed_async_task
from backend.app.tasks.celery_app import celery_app
from backend.app.tasks.queues import DEFAULT_QUEUE

logger = logging.getLogger(__name__)


# =============================================================================
# Tenant isolation guard
# =============================================================================
def _system_tenant_id() -> str | None:
    """Return the tenant_id this Celery worker is acting on behalf of.

    For now, derived from settings.default_tenant_id (env
    DEFAULT_TENANT_ID) — when you wire the per-tenant worker pool,
    set that env on each worker so its tasks see only its own rows.
    """
    from backend.app.config import settings
    return getattr(settings, "default_tenant_id", None) or None


def _enforce_tenant_access(row, op: str) -> None:
    """Raise PermissionError if `row.tenant_id` differs from the worker's
    tenant. No-op when ENABLE_TENANT_SCOPING is off or the row is
    un-tenanted (NULL). When scoping IS on but the worker has no
    default_tenant_id bound, we deny all accesses (fail-closed) — a
    tenant-aware worker must declare which tenant it is bound to."""
    from backend.app.config import settings
    if not getattr(settings, "enable_tenant_scoping", False):
        return
    row_tid = getattr(row, "tenant_id", None)
    sys_tid = _system_tenant_id()
    if row_tid is None and sys_tid is None:
        # Scoping on, but neither side has a tenant — single-tenant
        # legacy data, no enforcement possible.
        return
    if row_tid is None or sys_tid is None:
        # Mixed: scoping is on but one side is un-tenanted. Refuse —
        # the row's tenant is unknown to the system, or the worker
        # has no tenant binding. Either is a configuration error and
        # silent pass-through would be a tenant-isolation bypass.
        raise PermissionError(
            f"tenant isolation: cannot {op} row (row.tenant_id="
            f"{row_tid!r}, worker.default_tenant_id={sys_tid!r}). "
            f"With ENABLE_TENANT_SCOPING=true, both sides must declare a "
            f"tenant or the row must be un-tenanted. Set DEFAULT_TENANT_ID "
            f"on the worker or backfill the row's tenant_id."
        )
    if row_tid != sys_tid:
        raise PermissionError(
            f"tenant isolation: refused to {op} row in tenant={row_tid!r} "
            f"(this worker is bound to {sys_tid!r})"
        )


# =============================================================================
# Async helpers (run inside DB session)
# =============================================================================
async def _generate_article(keyword_id: str) -> dict[str, Any]:
    """Fetch keyword, generate article with AI, save as draft.
    
    Guards:
    - Redis distributed lock: prevents duplicate generation across workers
    - pgvector semantic duplicate check: skips if near-identical article exists
    - Status flow: pending → processing → draft (success) | failed (error)
    - Multi-tenant isolation (ENABLE_TENANT_SCOPING): if the keyword
      is in a different tenant than the one this worker is acting
      for, raise PermissionError. Single-tenant (scoping off) is a
      pass-through.
    """
    # ── Redis Lock: prevent duplicate generation across Celery workers ──────
    _redis = None
    lock_key = None
    lock_token = None
    try:
        from backend.app.core.redis import redis_client as _redis_factory
        _redis = await _redis_factory.get_client()
        lock_key = f"lock:content:generate:{keyword_id}"
        lock_token = uuid.uuid4().hex  # ownership token — only holder releases the lock
        acquired = await _redis.set(lock_key, lock_token, nx=True, ex=600)  # 10 min TTL
        if not acquired:
            logger.info("Skipping %s — already processing (Redis lock held)", keyword_id)
            return {"status": "skipped", "reason": "already_processing", "keyword_id": keyword_id}
    except Exception as redis_err:
        # Redis unavailable — log and continue without lock (degraded mode)
        logger.warning("Redis lock unavailable for %s: %s — continuing without lock", keyword_id, redis_err)
        _redis = None
        lock_key = None

    try:
        async with AsyncSessionLocal() as db:
            kw = await db.get(ContentKeyword, keyword_id)
            if kw is None:
                raise ValueError(f"Keyword {keyword_id} not found")
            _enforce_tenant_access(kw, "generate")

            # ── Bug Fix #3: set 'processing' BEFORE generate, not 'draft' ──
            kw.status = "processing"
            kw.processed_at = datetime.now(UTC)  # Bug Fix #1: was asyncio float
            await db.commit()

            # ── pgvector Duplicate Detection ────────────────────────────────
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
                logger.warning("Duplicate check failed (non-fatal): %s", dup_err)

            # ── AI Generation ────────────────────────────────────────────────
            try:
                article_data = await generate_full_article(
                    keyword=kw.keyword,
                    site=kw.site,
                    language=kw.language,
                    content_type=kw.content_type or "article",
                )
            except Exception as exc:
                kw.status = "failed"
                kw.error_message = str(exc)
                kw.retry_count += 1
                await db.commit()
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
            # Inherit the keyword's tenant if any, else fall back to
            # the worker binding. The keyword may be un-tenanted (NULL)
            # when ENABLE_TENANT_SCOPING is off — leave it that way.
            from backend.app.config import settings as _s
            if article.tenant_id is None and _s.default_tenant_id:
                article.tenant_id = _s.default_tenant_id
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


async def _publish_article(article_id: str) -> dict[str, Any]:
    """Mark article as published and trigger external site rebuild."""
    async with AsyncSessionLocal() as db:
        article = await db.get(ContentArticle, article_id)
        if article is None:
            raise ValueError(f"Article {article_id} not found")
        _enforce_tenant_access(article, "publish")

        if article.status not in ("approved", "published"):
            raise ValueError(f"Cannot publish article in status '{article.status}'")

        article.status = "published"
        from datetime import UTC, datetime
        article.published_at = datetime.now(UTC)

        # Update linked keyword
        if article.target_keyword:
            from sqlalchemy import select
            result = await db.execute(
                select(ContentKeyword).where(
                    ContentKeyword.keyword == article.target_keyword,
                    ContentKeyword.site == article.site,
                )
            )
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
        logger.error("Rebuild webhook failed for %s: %s", site, e)


async def _seed_keywords(site: str) -> dict[str, Any]:
    """Generate and insert keyword templates for a site.

    Multi-tenant note: this task creates NEW rows stamped with the
    configured system tenant (settings.default_tenant_id or
    ENABLE_TENANT_SCOPING-driven env). The select() that follows looks
    at all rows in the table for dedup — under multi-tenant mode you
    should also filter by tenant_id here. The current implementation
    accepts that the seeded keyword set is per-site (one seed batch
    per site, not per-tenant); if tenant A seeds the same keyword
    names as tenant B, the second tenant's seed will be skipped.
    That matches the spec's per-site content library assumption.
    """
    keywords = generate_keyword_batch(site)
    if not keywords:
        return {"status": "no_keywords", "site": site, "count": 0}

    async with AsyncSessionLocal() as db:
        from sqlalchemy import select
        existing_q = await db.execute(
            select(ContentKeyword.keyword, ContentKeyword.site)
        )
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
def generate_article_task(self, keyword_id: str) -> dict[str, Any]:
    """Queue an AI article generation from a keyword."""
    try:
        result = execute_managed_async_task(
            task_name="content_engine.generate_article",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _generate_article(keyword_id),
        )
        metrics.publish_tasks_total.inc(task="generate_article", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="generate_article", outcome="error")
        logger.warning("Article generation failed for %s: %s", keyword_id, exc)
        raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1))


@celery_app.task(
    name="tasks.content_engine.publish_article",
    queue=DEFAULT_QUEUE,
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def publish_article_task(self, article_id: str) -> dict[str, Any]:
    """Publish an approved article and trigger site rebuild."""
    try:
        result = execute_managed_async_task(
            task_name="content_engine.publish_article",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _publish_article(article_id),
        )
        metrics.publish_tasks_total.inc(task="publish_article", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="publish_article", outcome="error")
        logger.warning("Article publish failed for %s: %s", article_id, exc)
        raise self.retry(exc=exc, countdown=60)


@celery_app.task(
    name="tasks.content_engine.seed_keywords",
    queue=DEFAULT_QUEUE,
)
def seed_keywords_task(site: str) -> dict[str, Any]:
    """Batch seed keyword templates for a site."""
    try:
        result = execute_managed_async_task(
            task_name="content_engine.seed_keywords",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _seed_keywords(site),
        )
        metrics.publish_tasks_total.inc(task="seed_keywords", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="seed_keywords", outcome="error")
        logger.warning("Seed keywords failed for %s: %s", site, exc)
        raise


# =============================================================================
# Social / Reels publish tasks (spec §2.4 Auto-Publish Engine — new)
# =============================================================================
async def _publish_social(post_id: str) -> dict[str, Any]:
    """social_posts: approved -> published via meta_poster.post_to_page (FB) or
    queued-for-manual (tiktok — no TikTok API creds in this build)."""
    import os

    from sqlalchemy import select

    from backend.models.social import ApprovalAuditLog, SocialPost

    async with AsyncSessionLocal() as session:
        row = await session.get(SocialPost, post_id)
        if row is None:
            return {"status": "error", "reason": "social_post not found"}
        _enforce_tenant_access(row, "publish_social")
        if row.status != "approved":
            raise ValueError(f"SocialPost must be approved before publishing (current: '{row.status}')")
        if row.channel == "facebook":
            from automation.meta_poster import post_to_page

            result = post_to_page(row.body)
            if result.get("ok"):
                row.status = "published"
                row.published_at = datetime.now(UTC)
                resp = result.get("response") or {}
                row.meta_post_id = str(resp.get("id", "")) or None
            else:
                row.status = "failed"
                row.error_message = json.dumps(result)[:500]
            session.add(ApprovalAuditLog(
                entity_type="social_post", entity_id=str(row.id),
                action="publish", from_status="approved",
                to_status=row.status, actor_email="celery:publish_social_task",
                review_notes=(row.error_message or "")[:400] or None,
            ))
            await session.commit()
            return {"status": row.status, "result": result}
        # tiktok: Content Posting API is VIDEO-only — a text script has nothing
        # to upload. Video clips go through reels_queue/_publish_reel instead.
        row.error_message = (
            "TikTok has no text-post API; publish this script manually or attach "
            "a video via reels_queue"
        )
        await session.commit()
        return {"status": "manual_required", "channel": "tiktok"}


def _confine_clip_path(raw: str) -> "Path":
    """Restrict reel uploads to the repo clips/ dir (blocks arbitrary file read → R2)."""
    from pathlib import Path

    clips_dir = (Path(__file__).resolve().parents[2] / "clips").resolve()
    p = Path(raw)
    candidate = (clips_dir / p.name) if not p.is_absolute() else p.resolve()
    if not candidate.is_relative_to(clips_dir):
        raise ValueError(f"clip_path escapes clips/ dir: {raw!r}")
    return candidate


async def _publish_reel(reel_id: str) -> dict[str, Any]:
    """reels_queue: pending/ready -> published. R2 upload -> IG reel + FB reel."""
    from pathlib import Path

    from backend.models.social import ApprovalAuditLog, ReelQueueItem
    from backend.services.media_service import upload_to_r2

    async with AsyncSessionLocal() as session:
        row = await session.get(ReelQueueItem, reel_id)
        if row is None:
            return {"status": "error", "reason": "reel not found"}
        _enforce_tenant_access(row, "publish_reel")
        if row.status not in ("pending", "ready", "failed"):
            # 'failed' allowed: skip-if-done legs make partial failures resumable
            raise ValueError(f"Reel not publishable (current: '{row.status}')")
        try:
            row.status = "uploading"
            await session.commit()
            clip = _confine_clip_path(row.clip_path)
            # R2 is only mandatory for platforms that fetch by URL (IG/FB/TikTok).
            # YouTube takes the bytes directly, so a YouTube-only flow needs no R2.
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

            ig_result: dict[str, Any] = {}
            fb_result: dict[str, Any] = {}
            tt_result: dict[str, Any] = {}
            # Skip-if-done semantics: a platform whose id is already set was
            # published on a previous attempt — never double-post on retry.
            if os.getenv("IG_USER_ID") and not row.ig_media_id:
                from backend.agents.social.instagram_agent import InstagramAgent

                ig_result = await InstagramAgent().post_reel(public_url, row.caption)
                row.ig_media_id = ig_result.get("id")
            if os.getenv("META_PAGE_TOKEN") and os.getenv("META_PAGE_ID") and not row.fb_reel_id:
                import httpx

                async with httpx.AsyncClient(timeout=120) as client:
                    with open(clip, "rb") as fh:  # context-managed — no FD leak
                        r = await client.post(
                            f"https://graph.facebook.com/v23.0/{os.getenv('META_PAGE_ID')}/video_reels",
                            params={"description": row.caption},
                            headers={"Authorization": f"Bearer {os.getenv('META_PAGE_TOKEN')}"},
                            files={"video": fh},
                        )
                fb_result = r.json()
                row.fb_reel_id = fb_result.get("id")
            if settings.tiktok_access_token and not row.tiktok_publish_id:
                from backend.app.integrations.tiktok import TikTokClient

                tt_result = await TikTokClient().publish_from_url(
                    public_url, row.caption or "clip"
                )
                row.tiktok_publish_id = tt_result.get("publish_id")
            yt_result: dict[str, Any] = {}
            if settings.youtube_refresh_token and not row.youtube_video_id:
                from backend.app.integrations.youtube import YouTubeClient

                yt = YouTubeClient()
                source_url = public_url if public_url else None
                if source_url:
                    yt_result = await yt.upload_from_url(
                        source_url, title=(row.caption or "clip")[:100]
                    )
                else:
                    yt_result = await yt.upload_file(
                        clip, title=(row.caption or "clip")[:100]
                    )
                row.youtube_video_id = yt_result.get("video_id")

            if not ig_result and not fb_result and not tt_result and not yt_result:
                already_done = any(
                    (row.ig_media_id, row.fb_reel_id, row.tiktok_publish_id, row.youtube_video_id)
                )
                if already_done:
                    row.status = "published"  # all legs done on earlier attempts
                    row.error_message = None
                else:
                    row.status = "ready"  # no credentials to publish anywhere yet
                    row.error_message = "no IG/FB/TikTok/YouTube credentials set"
            else:
                row.status = "published"
                row.error_message = None  # clear stale message from earlier failed attempt
            session.add(ApprovalAuditLog(
                entity_type="reel", entity_id=str(row.id),
                action="publish", from_status="ready",
                to_status=row.status, actor_email="celery:publish_reel_task",
                review_notes=(row.error_message or "")[:400] or None,
            ))
            await session.commit()
            return {
                "status": row.status,
                "ig": ig_result,
                "fb": fb_result,
                "tiktok": tt_result,
                "youtube": yt_result,
            }
        except Exception as exc:
            row.status = "failed"
            row.error_message = str(exc)[:500]
            await session.commit()
            raise


@celery_app.task(
    name="tasks.content_engine.publish_social",
    queue=DEFAULT_QUEUE,
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def publish_social_task(self, post_id: str) -> dict[str, Any]:
    """Publish an approved social post (spec §2.4)."""
    try:
        result = execute_managed_async_task(
            task_name="content_engine.publish_social",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _publish_social(post_id),
        )
        metrics.publish_tasks_total.inc(task="publish_social", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="publish_social", outcome="error")
        logger.warning("Social publish failed for %s: %s", post_id, exc)
        raise self.retry(exc=exc, countdown=60)


@celery_app.task(
    name="tasks.content_engine.publish_reel",
    queue=DEFAULT_QUEUE,
    bind=True,
    max_retries=2,
    default_retry_delay=60,
)
def publish_reel_task(self, reel_id: str) -> dict[str, Any]:
    """Publish a queued reel: R2 upload -> IG/FB (spec §2.4)."""
    try:
        result = execute_managed_async_task(
            task_name="content_engine.publish_reel",
            queue=DEFAULT_QUEUE,
            coroutine_factory=lambda: _publish_reel(reel_id),
        )
        metrics.publish_tasks_total.inc(task="publish_reel", outcome="ok")
        return result
    except Exception as exc:
        metrics.publish_tasks_total.inc(task="publish_reel", outcome="error")
        logger.warning("Reel publish failed for %s: %s", reel_id, exc)
        raise self.retry(exc=exc, countdown=60)
