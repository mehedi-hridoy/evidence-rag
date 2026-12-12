"""Postgres-backed EmbeddingCache: a thin wrapper over adapters/storage/embeddings.py."""

from collections.abc import Mapping, Sequence

import numpy as np

from evidencerag.adapters.storage import embeddings
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.embedding import Vector


class PgEmbeddingCache:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def get_many(self, model: str, revision: str, hashes: Sequence[str]) -> dict[str, Vector]:
        async with self._pool.connection() as conn:
            found = await embeddings.get_many(
                conn, model=model, revision=revision, text_hashes=hashes
            )
        return {h: np.asarray(v, dtype=np.float32) for h, v in found.items()}

    async def put_many(self, model: str, revision: str, items: Mapping[str, Vector]) -> None:
        if not items:
            return
        vectors = {h: v.tolist() for h, v in items.items()}
        async with self._pool.connection() as conn, conn.transaction():
            await embeddings.insert_many(conn, model=model, revision=revision, vectors=vectors)
