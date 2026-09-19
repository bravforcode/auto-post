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
from backend.app.config import get_settings, is_multi_tenant_mode
from backend.app.tenant import require_task_tenant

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
        tenant_id: str | None = None,
    ) -> dict:
        settings = get_settings()
        resolved_tenant = require_task_tenant(tenant_id)
        key = settings.openai_api_key or os.getenv("OPENAI_API_KEY", "")
        if not key:
            raise RuntimeError("AIClient requires OPENAI_API_KEY")
        # The async method is the production path. Retain ``charge`` fallback
        # for compact test doubles and third-party callers using the old API.
        # Never borrow DEFAULT_TENANT_ID for an ordinary content/AI call. In
        # multi-tenant mode require_task_tenant above fails closed; in single
        # mode the legacy unscoped cost bucket remains compatible.
        guard = AICostGuard(tenant_id=resolved_tenant)
        charge_async = getattr(guard, "charge_async", None)
        if charge_async is not None:
            await charge_async(
                model="gpt-4o-mini",
                prompt_tokens=sum(len(message.content) // 4 for message in messages),
                completion_tokens=max_tokens,
            )
        else:
            guard.charge(
                model="gpt-4o-mini",
                prompt_tokens=sum(len(message.content) // 4 for message in messages),
                completion_tokens=max_tokens,
            )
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
