import asyncio

import numpy as np
import pytest

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache

pytestmark = pytest.mark.integration


async def _scenario(url: str) -> None:
    pool = create_pool(url)
    await pool.open()
    try:
        fake = FakeEmbedder()
        cached = CachedEmbedder(fake, PgEmbeddingCache(pool))
        first = await cached.embed("passage", ["a", "b"])
        second = await cached.embed("passage", ["a", "b"])
        assert fake.calls == 1  # second call is served from Postgres
        assert all(x.dtype == np.float32 for x in second)
        assert [v.tobytes() for v in first] == [v.tobytes() for v in second]
    finally:
        await pool.close()


def test_round_trip_is_byte_exact_and_second_call_hits_cache(migrated_db_url: str) -> None:
    asyncio.run(_scenario(migrated_db_url))


async def _awkward(url: str) -> None:
    pool = create_pool(url)
    await pool.open()
    try:
        vec = (await FakeEmbedder().embed("passage", ["exact"]))[0]
        vec[0] = np.float32(1e-38)
        vec[1] = np.nextafter(np.float32(1), np.float32(2))
        cache = PgEmbeddingCache(pool)
        await cache.put_many("m", "r", {"h": vec})
        got = (await cache.get_many("m", "r", ["h"]))["h"]
        assert got.tobytes() == vec.tobytes()
        assert await cache.get_many("m", "other-revision", ["h"]) == {}
    finally:
        await pool.close()


def test_awkward_float32_values_survive_and_revision_scopes_key(migrated_db_url: str) -> None:
    asyncio.run(_awkward(migrated_db_url))
