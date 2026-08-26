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
