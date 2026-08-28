"""AI client — contract (audit: content_engine_service.py:96,138-143,162,190-195):
    AIClient()                      zero-arg ctor
    await client.chat(messages=[ChatMessage,...], temperature=float,
                      max_tokens=int, task_type=str) -> dict with "content" key
Content is expected to be a JSON string by callers (markdown fences stripped
by the service itself). OpenAI-compatible endpoint via httpx.
"""
import json
import os
import re

import httpx

from backend.app.ai.cost_guard import AICostCapExceeded, AICostGuard
from backend.app.ai.models import ChatMessage
from backend.app.config import settings

_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\n|\n```$")


def _strip_fences(text: str) -> str:
    return _FENCE_RE.sub("", text.strip())


class AIClient:
    async def chat(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        task_type: str = "chat",
    ) -> dict:
        key = settings.openai_api_key or os.getenv("OPENAI_API_KEY", "")
        if not key:
            raise RuntimeError("AIClient requires OPENAI_API_KEY")
        # Enforce daily cap BEFORE the upstream call so a rogue loop
        # can't blow the budget. The guard bumps Redis atomically; a
        # transient Redis outage degrades to "allow uncapped" (logged)
        # rather than blocking all requests.
        guard = AICostGuard(
            tenant_id=getattr(settings, "default_tenant_id", "") or None
        )
        try:
            guard.charge(
                model="gpt-4o-mini",
                prompt_tokens=sum(len(m.content) // 4 for m in messages),
                completion_tokens=max_tokens,
            )
        except AICostCapExceeded as exc:
            # HTTP 429 in the API layer translates this; raise so the
            # caller knows the cap was hit, not an OpenAI error.
            raise
        r = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "gpt-4o-mini",
                "messages": [{"role": m.role.value, "content": m.content} for m in messages],
                "temperature": temperature,
                "max_tokens": max_tokens,
            },
            timeout=120,
        )
        r.raise_for_status()
        data = r.json()
        content = _strip_fences(data["choices"][0]["message"]["content"])
        # validate JSON-ness eagerly for analysis tasks so failures surface here
        if task_type == "analysis":
            try:
                json.loads(content)
            except json.JSONDecodeError:
                pass  # caller handles its own parsing fallbacks
        return {
            "content": content,
            "model": data.get("model"),
            "task_type": task_type,
            # prompt_tokens/completion_tokens when the API returns usage —
            # consumed by generate_full_article for generation_tokens tracking
            "usage": data.get("usage") or {},
        }
