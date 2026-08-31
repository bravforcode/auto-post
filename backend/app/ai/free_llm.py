"""Multi-provider LLM client — uses free tiers only.

Providers (in priority order):
  1. Groq (Llama 3.3 70B) — fastest, 30 RPM, 14.4K RPD
  2. Google Gemini 2.5 Flash — 15 RPM, 1.5K RPD
  3. Static template fallback — when no key / quota exhausted

Usage:
    from backend.app.ai.free_llm import generate_text
    text = generate_text(prompt="...", max_tokens=500, temperature=0.7)

Env vars:
    GROQ_API_KEY       — get from https://console.groq.com (free)
    GEMINI_API_KEY     — get from https://aistudio.google.com (free)
    LLM_PROVIDER       — "groq" | "gemini" | "auto" (default)

Both keys are optional. With neither set, falls back to deterministic
templates (so the pipeline never breaks — just less creative output).
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- config

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "auto").lower()

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_MODEL = "llama-3.3-70b-versatile"  # 70B, 128K context

GEMINI_MODEL = "gemini-2.5-flash"

# --------------------------------------------------------------------------- health

_PROVIDER_HEALTH: dict[str, float] = {}


def _mark_unhealthy(provider: str, cooldown_sec: int = 60) -> None:
    """Disable provider for cooldown_sec after a failure (avoids hammering)."""
    _PROVIDER_HEALTH[provider] = time.time() + cooldown_sec
    logger.warning("LLM provider %s marked unhealthy for %ds", provider, cooldown_sec)


def _is_healthy(provider: str) -> bool:
    return _PROVIDER_HEALTH.get(provider, 0) < time.time()


# --------------------------------------------------------------------------- groq

def _groq_generate(prompt: str, max_tokens: int, temperature: float) -> str | None:
    if not GROQ_API_KEY or not _is_healthy("groq"):
        return None
    try:
        import urllib.request

        body = {
            "model": GROQ_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        req = urllib.request.Request(
            f"{GROQ_BASE_URL}/chat/completions",
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        logger.warning("groq generate failed: %s", exc)
        _mark_unhealthy("groq", 120)
        return None


# --------------------------------------------------------------------------- gemini

def _gemini_generate(prompt: str, max_tokens: int, temperature: float) -> str | None:
    if not GEMINI_API_KEY or not _is_healthy("gemini"):
        return None
    try:
        import urllib.request

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
        )
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": temperature,
            },
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as exc:
        logger.warning("gemini generate failed: %s", exc)
        _mark_unhealthy("gemini", 120)
        return None


# --------------------------------------------------------------------------- public API

def generate_text(
    prompt: str,
    max_tokens: int = 500,
    temperature: float = 0.7,
    *,
    provider: str | None = None,
) -> str:
    """Generate text using the best available free LLM.

    Returns the generated text, or raises RuntimeError if all providers
    are unavailable. For graceful degradation, use ``try_generate_text``.
    """
    out = try_generate_text(prompt, max_tokens, temperature, provider=provider)
    if out is None:
        raise RuntimeError("no LLM provider available (set GROQ_API_KEY or GEMINI_API_KEY)")
    return out


def try_generate_text(
    prompt: str,
    max_tokens: int = 500,
    temperature: float = 0.7,
    *,
    provider: str | None = None,
) -> str | None:
    """Same as generate_text but returns None instead of raising on failure."""
    requested = (provider or LLM_PROVIDER).lower()

    # explicit provider requested
    if requested == "groq":
        return _groq_generate(prompt, max_tokens, temperature)
    if requested == "gemini":
        return _gemini_generate(prompt, max_tokens, temperature)

    # auto: groq first (faster, more generous), gemini fallback
    out = _groq_generate(prompt, max_tokens, temperature)
    if out is not None:
        return out
    out = _gemini_generate(prompt, max_tokens, temperature)
    if out is not None:
        return out

    logger.warning("all LLM providers unavailable; prompt was: %s...", prompt[:80])
    return None


# --------------------------------------------------------------------------- specialized helpers

def generate_video_script(
    topic: str,
    *,
    niche: str = "tech tips thai",
    duration_sec: int = 30,
    language: str = "th",
) -> dict[str, Any]:
    """Generate a YouTube Shorts script (hook + body + CTA).

    Returns a dict with keys: hook, body, cta, hashtags, title, description.
    Falls back to a deterministic template if no LLM is available.
    """
    prompt = f"""You are a Thai content creator writing a YouTube Shorts script.
Topic: {topic}
Niche: {niche}
Duration: {duration_sec} seconds
Language: Thai (informal, conversational, hook-driven first 3 seconds)

Output ONLY valid JSON with these fields:
- hook: 1 sentence, max 15 words, attention-grabbing
- body: 3-5 bullet points, each ≤ 1 line, the value
- cta: 1 sentence, ask viewer to follow/click
- title: ≤ 60 chars, includes main keyword
- description: ≤ 200 chars, includes 3-5 hashtags
- hashtags: array of 3-5 strings, no # prefix

Return JSON only, no markdown fences, no commentary."""

    out = try_generate_text(prompt, max_tokens=600, temperature=0.8)
    if out is None:
        # Deterministic template fallback
        return _template_script(topic, niche, language)

    # Strip markdown fences if present
    out = out.strip()
    if out.startswith("```"):
        out = out.split("\n", 1)[1].rsplit("```", 1)[0].strip()

    try:
        return json.loads(out)
    except json.JSONDecodeError:
        logger.warning("LLM returned non-JSON; using template fallback")
        return _template_script(topic, niche, language)


def _template_script(topic: str, niche: str, language: str) -> dict[str, Any]:
    """Deterministic fallback when no LLM is available."""
    if language == "th":
        return {
            "hook": f"รู้ไหม? {topic} ทำแบบนี้ได้ใน 30 วิ",
            "body": [
                f"ขั้น 1: เปิด {topic}",
                f"ขั้น 2: กดปุ่มที่ถูกต้อง",
                f"ขั้น 3: รอ 30 วิ",
                f"เสร็จแล้ว! แชร์ต่อด้วยนะ",
            ],
            "cta": "กดติดตาม เพื่อเทคนิคแบบนี้อีก!",
            "title": f"เทคนิค {topic} ที่คนส่วนใหญ่ไม่รู้",
            "description": f"เรียนรู้ {topic} แบบเร็วๆ ใน 30 วินาที #{topic} #เทคนิค #สอน",
            "hashtags": [topic.replace(" ", ""), "เทคนิค", "สอน", "tiktok", "shorts"],
        }
    return {
        "hook": f"Did you know? {topic} in 30 seconds",
        "body": [
            f"Step 1: Open {topic}",
            "Step 2: Press the right button",
            "Step 3: Wait 30s",
            "Done! Share this",
        ],
        "cta": "Follow for more tips like this!",
        "title": f"{topic} hack nobody tells you",
        "description": f"Learn {topic} in 30 seconds #{topic} #tips #tutorial",
        "hashtags": [topic.replace(" ", ""), "tips", "tutorial", "tiktok", "shorts"],
    }
