import asyncio

import pytest

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.storage.llm_cache import PgLLMCacheStore
from evidencerag.core.llm import Message

pytestmark = pytest.mark.integration


async def _scenario(url: str) -> None:
    pool = create_pool(url)
    await pool.open()
    try:
        fake = FakeLLMClient("hello there")
        cached = CachedLLMClient(fake, PgLLMCacheStore(pool))
        msgs = [Message("user", "q")]
        first = await cached.complete(msgs, "m", seed=1)
        second = await cached.complete(msgs, "m", seed=1)
        assert fake.calls == 1
        assert first.text == second.text and second.cache_hit
        assert first.usage is not None
    finally:
        await pool.close()


def test_second_identical_request_is_served_from_postgres(migrated_db_url: str) -> None:
    asyncio.run(_scenario(migrated_db_url))
