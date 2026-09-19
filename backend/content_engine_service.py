"""Content engine services: AI writer, keyword research, affiliate injection."""
import asyncio
import hashlib
import json
import logging
import re
from typing import Any

from backend.app.ai.client import AIClient
from backend.app.ai.models import ChatMessage, MessageRole
from backend.app.config import is_multi_tenant_mode
from backend.app.tenant import require_task_tenant

logger = logging.getLogger(__name__)

_PERSISTED_ERROR_CODES = {
    "operation_failed",
    "dispatch_failed",
    "service_unavailable",
    "operation_timeout",
    "generation_failed",
    "invalid_ai_response",
    "invalid_analysis_result",
    "analysis_failed",
    "cleanup_failed",
    "provider_rejected",
    "publish_failed",
    "ai_budget_exceeded",
    "ai_cost_guard_unavailable",
    "tenant_access_denied",
}
_URL_RE = re.compile(r"(?i)\b(?:https?|redis|postgres(?:ql)?|amqps?)://[^\s]+")
_CREDENTIAL_RE = re.compile(
    r"(?i)(?P<key>\b(?:authorization|password|passwd|secret|token|api[\s_-]?key|dsn)\b)"
    r"\s*[\"']?\s*[:=]\s*[\"']?[^,;}\]\r\n]+"
)
_LONG_MATERIAL_RE = re.compile(r"\b[A-Za-z0-9_./+=:-]{32,}\b")
_RECEIPT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,254}")
_RECEIPT_ID_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-"
    r"[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}"
)
_RECEIPT_ID_NUMERIC_RE = re.compile(r"[0-9]+(?:_[0-9]+)?")


class PartialGenerationError(RuntimeError):
    """Raised when any article section fails to generate."""


def _redact_text(value: Any, *, max_length: int) -> str:
    """Redact credential-shaped material before bounded persistence/logging."""
    detail = str(value)
    detail = _URL_RE.sub("[redacted-url]", detail)
    detail = _CREDENTIAL_RE.sub(
        lambda match: f"{match.group('key')}=[redacted]",
        detail,
    )
    detail = _LONG_MATERIAL_RE.sub("[redacted-material]", detail)
    detail = " ".join(detail.split())
    return detail[:max(1, max_length)]


def sanitize_receipt_id(value: Any, *, max_length: int = 255) -> str | None:
    """Return a bounded, structurally safe provider receipt ID.

    Receipt IDs cross both task-result and durable-model boundaries.  They
    are therefore accepted only as canonical ASCII identifiers, never URLs,
    credential-shaped material, whitespace/control text, or opaque material
    that the normal persistence redactor would collapse.  Numeric provider
    IDs, common numeric composite IDs, and UUID receipts remain supported.
    """
    if value is None or isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    if isinstance(value, str) and value != value.strip():
        return None
    candidate = str(value)
    if not candidate or len(candidate) > max_length or not candidate.isascii():
        return None
    if _RECEIPT_ID_RE.fullmatch(candidate) is None:
        return None
    lowered = candidate.lower()
    if lowered.startswith(("http:", "https:", "redis:", "postgres:", "amqp:")):
        return None
    if any(
        marker in lowered
        for marker in (
            "authorization",
            "bearer",
            "password",
            "passwd",
            "secret",
            "token",
            "api_key",
            "apikey",
            "dsn",
        )
    ):
        return None
    if _redact_text(candidate, max_length=max_length) != candidate and not (
        _RECEIPT_ID_UUID_RE.fullmatch(candidate)
        or _RECEIPT_ID_NUMERIC_RE.fullmatch(candidate)
    ):
        return None
    return candidate


def redact_exception_detail(exc: BaseException) -> str:
    """Return bounded log detail with URLs, credentials, and token material removed."""
    return _redact_text(f"{type(exc).__name__}: {exc}", max_length=256)


def sanitize_audit_note(value: Any, *, max_length: int = 400) -> str | None:
    """Bound and redact human/operator notes at the audit write boundary."""
    if value is None:
        return None
    note = _redact_text(value, max_length=max_length)
    return note or None


def sanitize_persisted_payload(value: Any, *, depth: int = 0) -> Any:
    """Keep persisted telemetry bounded and free of raw credential material."""
    if depth >= 3:
        return "[redacted-depth]"
    if isinstance(value, dict):
        return {
            str(key)[:100]: sanitize_persisted_payload(item, depth=depth + 1)
            for key, item in list(value.items())[:64]
        }
    if isinstance(value, list):
        return [sanitize_persisted_payload(item, depth=depth + 1) for item in value[:64]]
    if isinstance(value, tuple):
        return [sanitize_persisted_payload(item, depth=depth + 1) for item in value[:64]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return _redact_text(value, max_length=512) if isinstance(value, str) else value
    return _redact_text(value, max_length=256)


def sanitize_persisted_error(
    exc: BaseException,
    *,
    default_code: str = "operation_failed",
) -> str:
    """Map failures to a short stable DB code; never persist exception text."""
    code = default_code if default_code in _PERSISTED_ERROR_CODES else "operation_failed"
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    if "redis" in name or "broker" in message or "celery" in message:
        return "dispatch_failed"
    if "timeout" in name or "timed out" in message:
        return "operation_timeout"
    if "costcap" in name or "daily cap" in message:
        return "ai_budget_exceeded"
    if "costguard" in name or "cost enforcement" in message:
        return "ai_cost_guard_unavailable"
    if "json" in name or "json" in message:
        return "invalid_ai_response"
    if "analysis" in name or "worker" in name:
        return "analysis_failed"
    if "cleanup" in name:
        return "cleanup_failed"
    if "provider" in name:
        return "provider_rejected"
    if "permission" in name or "tenant" in message and "isolat" in message:
        return "tenant_access_denied"
    return code


def sanitize_persisted_error_text(
    value: Any,
    *,
    default_code: str = "operation_failed",
) -> str:
    """Convert untrusted text into a stable persisted error category."""
    if isinstance(value, str) and value in _PERSISTED_ERROR_CODES:
        return value
    return default_code if default_code in _PERSISTED_ERROR_CODES else "operation_failed"


def safe_exception_summary(
    exc: BaseException,
    *,
    default_code: str = "operation_failed",
) -> str:
    """Return only a bounded, stable category for task-boundary reporting."""
    return sanitize_persisted_error(exc, default_code=default_code)


def sanitized_retry_exception(
    exc: BaseException,
    *,
    default_code: str = "operation_failed",
) -> RuntimeError:
    """Create a retry exception that cannot carry provider/error text."""
    return RuntimeError(safe_exception_summary(exc, default_code=default_code))


def sanitized_task_exception(
    exc: BaseException,
    *,
    default_code: str = "operation_failed",
) -> Exception:
    """Create a safe exception for a Celery result boundary.

    A task may need to preserve a known exception subclass so its wrapper can
    choose retry semantics.  The replacement is constructed only from the
    stable category; if that subclass cannot safely accept one string, a plain
    ``RuntimeError`` is used.  Callers must raise it ``from None`` so the
    original traceback/message cannot become part of the serialized result.
    """
    safe_code = safe_exception_summary(exc, default_code=default_code)
    exception_type = type(exc)
    try:
        candidate = exception_type(safe_code)
    except Exception:
        candidate = RuntimeError(safe_code)
    if not isinstance(candidate, Exception) or str(candidate) != safe_code:
        candidate = RuntimeError(safe_code)
    candidate.__traceback__ = None
    candidate.__cause__ = None
    return candidate

# ---------------------------------------------------------------------------
# Prompt templates v1 — source of truth for scripts/seed_prompt_versions.py.
# generate_article_outline / write_article_section read the newest version of
# each template from the prompt_versions table (migration 0006) and fall back
# to these hardcoded constants when the table is empty/unreadable (see
# get_active_prompt). User/system templates are str.format templates: single
# braces are placeholders, doubled braces are literal JSON braces.
# ---------------------------------------------------------------------------

PROMPT_VERSION = 1

OUTLINE_SYSTEM_PROMPT_V1 = (
    "You are an expert SEO content strategist with 10+ years experience. "
    "Create a detailed, conversion-optimized article outline. "
    "Return ONLY valid JSON — no markdown, no explanation."
)

OUTLINE_USER_PROMPT_V1 = """
Keyword: {keyword}
Language: {language}
Site Type: {site}
Content Type: {content_type}
Target Length: {word_count} words

Return JSON structure:
{{
  "title": "SEO-optimized H1 title (60 chars max)",
  "meta_description": "155-char meta description with keyword",
  "slug": "url-friendly-slug",
  "sections": [
    {{
      "heading": "H2 heading text",
      "type": "intro|body|comparison|list|faq|conclusion",
      "word_count": 200,
      "subheadings": ["H3 text"]
    }}
  ],
  "faq": [
    {{"q": "question", "a": "brief answer"}}
  ],
  "affiliate_opportunities": ["slug1", "slug2"],
  "schema_type": "Article|HowTo|FAQPage|Review",
  "lsi_keywords": ["related term 1", "related term 2"]
}}
"""

SECTION_SYSTEM_PROMPT_V1 = (
    "You are a professional content writer specializing in {site} content. "
    "Write naturally, helpfully, and with genuine expertise. "
    "Rules:\n"
    "- Never mention AI wrote this\n"
    "- No fluff — every sentence must add value\n"
    "- Include specific examples, numbers, or real-world applications\n"
    "- Language: {language} (if Thai, write authentic Thai, NOT Google Translate)\n"
    "- Aim for E-E-A-T signals (Experience, Expertise, Authoritativeness, Trust)"
)

SECTION_USER_PROMPT_V1 = """
Article topic: {keyword}
Section to write: {heading}
Section type: {section_type}
Target word count: {word_count}
LSI keywords to naturally include: {lsi_keywords}

Write this section now:
"""

# task_name -> v1 template (task_names are stable DB identifiers)
PROMPT_TEMPLATES: dict[str, str] = {
    "article_outline_system": OUTLINE_SYSTEM_PROMPT_V1,
    "article_outline_user": OUTLINE_USER_PROMPT_V1,
    "article_section_system": SECTION_SYSTEM_PROMPT_V1,
    "article_section_user": SECTION_USER_PROMPT_V1,
}

_prompt_warned: set[str] = set()


def _warn_prompt_fallback(task_name: str, reason: str) -> None:
    if task_name not in _prompt_warned:
        _prompt_warned.add(task_name)
        logger.warning("prompt_versions: hardcoded v1 active for %s (%s)", task_name, reason)


async def get_active_prompt(task_name: str, fallback: str) -> str:
    """Newest prompt_versions.template for task_name.

    Fallback contract: when the table is empty, the task has no row, or the
    DB is unavailable/not yet migrated, returns the hardcoded v1 constant —
    generation NEVER blocks on prompt-versioning infrastructure.
    """
    try:
        from sqlalchemy import select

        from backend.app.database import AsyncSessionLocal
        from backend.models.ml import PromptVersion

        async with AsyncSessionLocal() as session:
            row = (
                await session.execute(
                    select(PromptVersion)
                    .where(PromptVersion.task_name == task_name)
                    .order_by(PromptVersion.version.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        if row is not None and row.template:
            return row.template
        _warn_prompt_fallback(task_name, "no rows in prompt_versions")
    except Exception as exc:
        _warn_prompt_fallback(
            task_name,
            f"table unavailable: {redact_exception_detail(exc)}",
        )
    return fallback


def _format_template(template: str, fallback: str, **kwargs: Any) -> str:
    """str.format with graceful fallback to the v1 template when a custom
    template from the DB has missing/extra placeholders."""
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError, ValueError) as exc:
        logger.warning(
            "prompt_versions: broken template (%s) — using v1",
            redact_exception_detail(exc),
        )
        return fallback.format(**kwargs)

# ---------------------------------------------------------------------------
# Keyword research templates (programmatic SEO)
# ---------------------------------------------------------------------------

KEYWORD_TEMPLATES = {
    "site_a": {
        "review": [
            "{tool} review",
            "{tool} review 2025",
            "is {tool} worth it",
            "{tool} honest review",
        ],
        "comparison": [
            "{tool_a} vs {tool_b}",
            "{tool_a} vs {tool_b} 2025",
            "best alternative to {tool}",
            "{tool} alternatives",
        ],
        "howto": [
            "how to use {tool}",
            "how to make money with {tool}",
            "{tool} tutorial for beginners",
            "{tool} guide 2025",
        ],
        "best": [
            "best {category} 2025",
            "best {category} for beginners",
            "top 10 {category}",
            "best free {category}",
        ],
    },
    "site_b": {
        "review": [
            "รีวิว {product}",
            "{product} ดีไหม",
            "{product} รีวิวจริง",
        ],
        "howto": [
            "วิธี{action}ด้วย {product}",
            "{product} ใช้ยังไง",
            "สอนใช้ {product}",
        ],
        "best": [
            "{category} ที่ดีที่สุด 2025",
            "{category} แนะนำ",
            "{category} ยอดนิยม",
        ],
    },
}

SITE_A_TOOLS = [
    "ChatGPT", "Claude AI", "Gemini", "Jasper AI", "Copy.ai",
    "Midjourney", "DALL-E", "Stable Diffusion", "Perplexity AI",
    "Notion AI", "Grammarly", "Writesonic", "Semrush", "Ahrefs",
]

SITE_A_CATEGORIES = [
    "AI writing tools", "SEO tools", "AI image generators",
    "keyword research tools", "content creation tools",
]

SITE_B_PRODUCTS = [
    "อาหารเสริมลดน้ำหนัก", "โปรตีน", "วิตามินรวม",
    "คอลลาเจน", "โอเมก้า 3", "ไซตี้",
]

SITE_B_ACTIONS = [
    "ลดน้ำหนัก", "เพิ่มกล้ามเนื้อ", "ดูแลผิว", "บำรุงสุขภาพ",
]

SITE_B_CATEGORIES = [
    "อาหารเสริม", "อาหารคลีน", "โปรแกรมออกกำลังกาย",
    "วิธีลดน้ำหนัก", "อาหารสุขภาพ",
]


async def generate_article_outline(
    keyword: str,
    site: str,
    language: str,
    content_type: str = "article",
    word_count: int = 2000,
    tenant_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Generate a structured article outline using the AI client.

    Returns (outline, usage) — usage is the raw token-usage dict from the API
    call (empty dict when unavailable). Prompts come from the prompt_versions
    table via get_active_prompt with hardcoded v1 fallback; _format_template
    keeps v1 output byte-identical to the previous f-string prompts.
    """
    client = AIClient()

    system_prompt = _format_template(
        await get_active_prompt("article_outline_system", OUTLINE_SYSTEM_PROMPT_V1),
        OUTLINE_SYSTEM_PROMPT_V1,
        site=site,
        language=language,
    )
    user_prompt = _format_template(
        await get_active_prompt("article_outline_user", OUTLINE_USER_PROMPT_V1),
        OUTLINE_USER_PROMPT_V1,
        keyword=keyword,
        language=language,
        site=site,
        content_type=content_type,
        word_count=word_count,
    )

    messages = [
        ChatMessage(role=MessageRole.SYSTEM, content=system_prompt),
        ChatMessage(role=MessageRole.USER, content=user_prompt),
    ]

    result = await client.chat(
        messages=messages,
        temperature=0.75,
        max_tokens=4000,
        task_type="analysis",
        tenant_id=tenant_id,
    )

    raw = result.get("content", "")
    # Extract JSON from potential markdown fences
    cleaned = re.sub(r"^```json\s*|\s*```$", "", raw.strip(), flags=re.MULTILINE)
    outline = json.loads(cleaned)
    return outline, result.get("usage") or {}


async def write_article_section(
    keyword: str,
    heading: str,
    section_type: str,
    word_count: int,
    language: str,
    site: str,
    lsi_keywords: list[str],
    usage_sink: list[dict[str, Any]] | None = None,
    tenant_id: str | None = None,
) -> str:
    """Write a single article section using the AI client.

    usage_sink: optional list — the raw token-usage dict from this call is
    appended to it so generate_full_article can accumulate across sections.
    Prompts come from prompt_versions via get_active_prompt with hardcoded v1
    fallback; _format_template keeps v1 output byte-identical.
    """
    client = AIClient()

    system_prompt = _format_template(
        await get_active_prompt("article_section_system", SECTION_SYSTEM_PROMPT_V1),
        SECTION_SYSTEM_PROMPT_V1,
        site=site,
        language=language,
    )
    user_prompt = _format_template(
        await get_active_prompt("article_section_user", SECTION_USER_PROMPT_V1),
        SECTION_USER_PROMPT_V1,
        keyword=keyword,
        heading=heading,
        section_type=section_type,
        word_count=word_count,
        lsi_keywords=", ".join(lsi_keywords[:5]),
    )

    messages = [
        ChatMessage(role=MessageRole.SYSTEM, content=system_prompt),
        ChatMessage(role=MessageRole.USER, content=user_prompt),
    ]

    result = await client.chat(
        messages=messages,
        temperature=0.7,
        max_tokens=3000,
        task_type="chat",
        tenant_id=tenant_id,
    )

    if usage_sink is not None:
        usage_sink.append(result.get("usage") or {})
    return result.get("content", "")


async def generate_full_article(
    keyword: str,
    site: str,
    language: str = "en",
    content_type: str = "article",
    word_count: int = 2000,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Full pipeline: outline → parallel sections → assemble → affiliate inject.

    Token accounting: accumulates prompt/completion usage across the outline
    call and every section call, returned as generation_tokens (+_prompt/_completion
    variants) for persistence on ContentArticle.generation_tokens.
    """

    def _tok(usage: dict[str, Any], key: str) -> int:
        try:
            return int(usage.get(key) or 0)
        except (TypeError, ValueError):
            return 0

    # Step 1: Generate outline
    outline, outline_usage = await generate_article_outline(
        keyword=keyword, site=site, language=language,
        content_type=content_type, word_count=word_count,
        tenant_id=tenant_id,
    )
    prompt_tokens = _tok(outline_usage, "prompt_tokens")
    completion_tokens = _tok(outline_usage, "completion_tokens")

    sections = outline.get("sections", [])
    lsi_keywords = outline.get("lsi_keywords", [])

    # Step 2: Write all sections in parallel (usage_sink collects per-call usage)
    section_usage: list[dict[str, Any]] = []
    tasks = []
    for section in sections:
        tasks.append(
            write_article_section(
                keyword=keyword,
                heading=section["heading"],
                section_type=section.get("type", "body"),
                word_count=section.get("word_count", 300),
                language=language,
                site=site,
                lsi_keywords=lsi_keywords,
                usage_sink=section_usage,
                tenant_id=tenant_id,
            )
        )

    section_results = await asyncio.gather(*tasks, return_exceptions=True)

    for usage in section_usage:
        prompt_tokens += _tok(usage, "prompt_tokens")
        completion_tokens += _tok(usage, "completion_tokens")

    failed_sections = [
        section.get("heading", "unknown")
        for section, result in zip(sections, section_results)
        if isinstance(result, Exception)
    ]
    if failed_sections:
        raise PartialGenerationError("one or more article sections failed")

    # Step 3: Assemble
    assembled_sections = []
    for section, result in zip(sections, section_results):
        if not isinstance(result, str):
            raise PartialGenerationError("one or more article sections failed")
        content = result

        if section.get("type") == "intro":
            assembled_sections.append(content)
        else:
            assembled_sections.append(f"## {section['heading']}\n\n{content}")

    full_content = "\n\n".join(assembled_sections)

    # Step 4: Add FAQ
    faq_items = outline.get("faq", [])
    if faq_items:
        faq_md = "\n\n## FAQ\n\n"
        for item in faq_items:
            faq_md += f"**Q: {item['q']}**\n\nA: {item['a']}\n\n"
        full_content += faq_md

    # Step 5: Affiliate injection (best-effort, no DB dependency at generation time)
    affiliate_suggestions = outline.get("affiliate_opportunities", [])
    full_content = await inject_affiliate_links(
        full_content,
        site,
        affiliate_suggestions,
        tenant_id=tenant_id,
    )

    actual_word_count = len(full_content.split())

    return {
        "title": outline["title"],
        "slug": outline["slug"],
        "meta_title": outline["title"][:60],
        "meta_description": outline["meta_description"],
        "content": full_content,
        "word_count": actual_word_count,
        "schema_type": outline.get("schema_type", "Article"),
        "affiliate_programs_used": affiliate_suggestions,
        "faq": faq_items,
        "lsi_keywords": lsi_keywords,
        "target_keyword": keyword,
        "generation_tokens": (prompt_tokens + completion_tokens) or None,
        "generation_prompt_tokens": prompt_tokens or None,
        "generation_completion_tokens": completion_tokens or None,
    }


async def inject_affiliate_links(
    content: str,
    site: str,
    suggested_programs: list[str] | None = None,
    max_injections: int = 3,
    tenant_id: str | None = None,
) -> str:
    """Inject affiliate CTAs by querying the AffiliateProgram table.

    Per spec review P1#1: the previous hardcoded FALLBACK_CTA map (semrush,
    jasper, hostinger, binance, ledger) is REMOVED. We now only link to
    programs that are actually seeded in the DB with status='active'.

    If no active programs exist for the site, we return content UNCHANGED
    (no fake URLs that 404 the user). Operator must seed real programs via
    scripts/seed_affiliate_programs.py (Task 8) before affiliate injection works.
    """
    from backend.app.database import AsyncSessionLocal
    from backend.models.content_engine import AffiliateProgram
    from sqlalchemy import select

    resolved_tenant = require_task_tenant(tenant_id)
    async with AsyncSessionLocal() as session:
        stmt = select(AffiliateProgram).where(
            AffiliateProgram.status == "active"
        )
        if site:
            stmt = stmt.where(AffiliateProgram.site == site)
        if is_multi_tenant_mode():
            stmt = stmt.where(AffiliateProgram.tenant_id == resolved_tenant)
        result = await session.execute(stmt)
        programs = result.scalars().all()

    if not programs:
        logger.warning(
            "inject_affiliate_links: no active AffiliateProgram rows for site=%s; "
            "returning content unchanged. Run scripts/seed_affiliate_programs.py to seed.",
            site,
        )
        return content

    # Build slug→(cta, url) map from DB rows
    slug_to_link: dict[str, tuple[str, str]] = {}
    for p in programs:
        cta = p.cta_text or f"Try {p.name} \u2192"
        slug_to_link[p.slug] = (cta, p.base_url)

    injected = 0
    lines = content.split("\n")
    result_lines = []
    for line in lines:
        if line.startswith("#") or line.startswith("```") or "[" in line:
            result_lines.append(line)
            continue
        if injected >= max_injections:
            result_lines.append(line)
            continue
        for slug, (cta, url) in slug_to_link.items():
            if slug.lower() in line.lower() and len(line) > 40:
                line += f"\n\n> **[{cta}]({url})**\n"
                injected += 1
                break
        result_lines.append(line)
    return "\n".join(result_lines)


def generate_keyword_batch(site: str) -> list[dict[str, Any]]:
    """Generate 100+ keywords for a site using templates."""
    keywords = []
    templates = KEYWORD_TEMPLATES.get(site, {})

    if site == "site_a":
        tools = SITE_A_TOOLS
        categories = SITE_A_CATEGORIES

        for tool in tools:
            for tpl in templates.get("review", []):
                keywords.append({
                    "keyword": tpl.format(tool=tool),
                    "content_type": "review",
                    "priority": 7,
                })
            for tpl in templates.get("howto", []):
                keywords.append({
                    "keyword": tpl.format(tool=tool),
                    "content_type": "how_to",
                    "priority": 6,
                })

        # Comparison keywords (tool vs tool)
        for i, tool_a in enumerate(tools[:8]):
            for tool_b in tools[i + 1 : i + 4]:
                keywords.append({
                    "keyword": f"{tool_a} vs {tool_b}",
                    "content_type": "comparison",
                    "priority": 9,
                })

        for category in categories:
            for tpl in templates.get("best", []):
                keywords.append({
                    "keyword": tpl.format(category=category),
                    "content_type": "listicle",
                    "priority": 8,
                })

    elif site == "site_b":
        products = SITE_B_PRODUCTS
        actions = SITE_B_ACTIONS
        categories = SITE_B_CATEGORIES

        for product in products:
            for tpl in templates.get("review", []):
                keywords.append({
                    "keyword": tpl.format(product=product),
                    "content_type": "review",
                    "priority": 7,
                    "language": "th",
                })
            for action in actions:
                for tpl in templates.get("howto", []):
                    keywords.append({
                        "keyword": tpl.format(product=product, action=action),
                        "content_type": "how_to",
                        "priority": 6,
                        "language": "th",
                    })

        for category in categories:
            for tpl in templates.get("best", []):
                keywords.append({
                    "keyword": tpl.format(category=category),
                    "content_type": "listicle",
                    "priority": 8,
                    "language": "th",
                })

    # Deduplicate
    seen = set()
    unique = []
    for kw in keywords:
        k = kw["keyword"].lower()
        if k not in seen:
            seen.add(k)
            unique.append({
                **kw,
                "site": site,
                "language": kw.get("language", "en"),
            })
    return unique


def compute_content_hash(content: str) -> str:
    """SHA256 hash for deduplication detection."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()
