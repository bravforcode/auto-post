"""LLM client — contract: `await llm_client.generate_completion(system_prompt=..., user_prompt=...) -> str`
(base_social_agent.py:161-163). OpenAI-compatible via httpx; no SDK dependency.
"""
import os

import httpx

from backend.app.config import settings


class LLMClient:
    async def generate_completion(
        self, system_prompt: str, user_prompt: str, max_tokens: int = 1000
    ) -> str:
        key = settings.openai_api_key or os.getenv("OPENAI_API_KEY", "")
        if not key:
            raise RuntimeError(
                "llm_client requires OPENAI_API_KEY (no AI backend configured in standalone build)"
            )
        r = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": "gpt-4o-mini",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "max_tokens": max_tokens,
            },
            timeout=60,
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


llm_client = LLMClient()
