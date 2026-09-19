"""Real-Redis smoke test for the atomic AI cost-reservation Lua script."""

from __future__ import annotations

import os
import uuid

import pytest


@pytest.mark.anyio
async def test_atomic_cost_reservation_rejects_a_cap_exceeding_second_call():
    if os.getenv("RUN_REDIS_INTEGRATION") != "1":
        pytest.skip("set RUN_REDIS_INTEGRATION=1 for the containerized Redis lane")

    import redis.asyncio as redis

    from backend.app.ai.cost_guard import _RESERVE_SCRIPT

    client = redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    key = f"autopost:test:cost-guard:{uuid.uuid4().hex}"
    try:
        first = await client.eval(_RESERVE_SCRIPT, 1, key, "0.60", "1.00", "60")
        second = await client.eval(_RESERVE_SCRIPT, 1, key, "0.60", "1.00", "60")
        assert int(first[0]) == 1
        assert float(first[1]) == pytest.approx(0.60)
        assert int(second[0]) == 0
        assert float(second[1]) == pytest.approx(0.60)
    finally:
        await client.delete(key)
        await client.aclose()
