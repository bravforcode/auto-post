"""Redis factory — contract: `redis_client.get_client() -> aioredis client`
awaited by tasks (content_engine_tasks.py:36-37); used for SET NX EX locks.
"""
from redis import asyncio as aioredis

from backend.app.config import settings


class RedisClientFactory:
    _client: aioredis.Redis | None = None
    _loop: object | None = None

    async def get_client(self) -> aioredis.Redis:
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        # Recreate if loop changed or client was created on a now-closed loop
        if self._client is None or self._loop is not loop:
            try:
                if self._client is not None:
                    # try close old client, ignore errors
                    try:
                        await self._client.aclose()  # type: ignore
                    except Exception:
                        pass
            except Exception:
                pass
            self._client = aioredis.from_url(
                settings.redis_url, decode_responses=True
            )
            self._loop = loop
        return self._client

    def clear_for_tests(self) -> None:
        """Test helper: drop cached client so next get_client creates fresh one."""
        self._client = None
        self._loop = None


redis_client = RedisClientFactory()
