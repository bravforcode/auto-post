"""Redis factory — contract: `redis_client.get_client() -> aioredis client`
awaited by tasks (content_engine_tasks.py:36-37); used for SET NX EX locks.
"""
from redis import asyncio as aioredis

from backend.app.config import settings


class RedisClientFactory:
    _client: aioredis.Redis | None = None

    async def get_client(self) -> aioredis.Redis:
        if self._client is None:
            self._client = aioredis.from_url(
                settings.redis_url, decode_responses=True
            )
        return self._client


redis_client = RedisClientFactory()
