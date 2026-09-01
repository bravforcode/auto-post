"""High-level content generation. Tries LLM, falls back to templates.

This is the entry point for all content generation in the system.
It hides the LLM/template/cost/cache complexity from callers.
"""
from __future__ import annotations
import json
import logging
from backend.app.ai.llm_client import LLMClient
from backend.app.ai.prompt_lib import build_prompt
from backend.app.ai.template_lib import template_script, template_blog_post, template_social_caption
from backend.app.ai.content_types import Script, BlogPost, SocialCaption

logger = logging.getLogger(__name__)


def _safe_parse_json(text: str) -> dict | None:
    """Parse JSON, tolerating markdown fences and trailing text."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:])
        if text.endswith("```"):
            text = text[:-3]
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end+1])
            except json.JSONDecodeError:
                pass
    return None


class ContentGenerator:
    """Use LLMClient for generation, fall back to templates on any failure."""

    def __init__(self, llm: LLMClient | None = None):
        self.llm = llm or LLMClient()

    def generate_script(
        self, topic: str, platform: str = "tiktok", language: str = "th",
        target_duration_sec: int = 30,
    ) -> Script:
        sys_prompt, user_prompt = build_prompt(topic, platform, language, target_duration_sec)
        raw = self.llm.generate(
            user_prompt, system=sys_prompt, max_tokens=600, temperature=0.8,
            topic=topic, platform=platform, language=language,
        )
        if raw:
            parsed = _safe_parse_json(raw)
            if parsed and "hook" in parsed and "body" in parsed:
                return Script(
                    hook=parsed.get("hook", ""),
                    body=parsed.get("body", []),
                    cta=parsed.get("cta", ""),
                    title=parsed.get("title", "")[:100],
                    description=parsed.get("description", "")[:200],
                    hashtags=parsed.get("hashtags", [])[:10],
                    language=language,
                    target_duration_sec=target_duration_sec,
                )
            logger.warning("generator_malformed_json platform=%s", platform)
        return template_script(topic, language=language, target_duration_sec=target_duration_sec)

    def generate_blog(self, topic: str, language: str = "th") -> BlogPost:
        sys_prompt, user_prompt = build_prompt(topic, "blog", language)
        raw = self.llm.generate(
            user_prompt, system=sys_prompt, max_tokens=2000, temperature=0.7,
            topic=topic, platform="blog", language=language,
        )
        if raw:
            parsed = _safe_parse_json(raw)
            if parsed and "title" in parsed and "body" in parsed:
                return BlogPost(
                    title=parsed.get("title", "")[:200],
                    body=parsed.get("body", ""),
                    meta_description=parsed.get("meta_description", "")[:160],
                    slug=parsed.get("slug", topic.lower().replace(" ", "-")[:60]),
                    target_keyword=parsed.get("target_keyword", topic),
                    secondary_keywords=parsed.get("secondary_keywords", []),
                    language=language,
                    word_count=len(parsed.get("body", "").split()),
                )
            logger.warning("generator_malformed_json platform=blog")
        return template_blog_post(topic, language=language)

    def generate_caption(self, topic: str, platform: str = "facebook", language: str = "th") -> SocialCaption:
        sys_prompt, user_prompt = build_prompt(topic, platform, language)
        raw = self.llm.generate(
            user_prompt, system=sys_prompt, max_tokens=400, temperature=0.7,
            topic=topic, platform=platform, language=language,
        )
        if raw:
            parsed = _safe_parse_json(raw)
            if parsed and "text" in parsed:
                return SocialCaption(
                    text=parsed.get("text", ""),
                    hashtags=parsed.get("hashtags", []),
                    media_url=parsed.get("media_url"),
                    cta_url=parsed.get("cta_url"),
                    language=language,
                    platform=platform,
                )
            logger.warning("generator_malformed_json platform=%s", platform)
        return template_social_caption(topic, platform=platform, language=language)
