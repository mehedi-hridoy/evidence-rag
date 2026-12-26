"""Build the fixed-256 and structure-256 e5 indexes of a collection (issue #51).

The ``build`` CLI only offers the fixed chunker, so the structure build goes through
``build_index`` directly. A build with the same documents and config is reused.

    cd backend && EVIDENCERAG_EMBEDDER=e5 uv run --extra model \
        python scripts/baseline51/build_indexes.py --collection exp-fastapi-v1
"""

import argparse
import asyncio
import time

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.factory import make_embedder_pair
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.chunking.fixed import FixedChunkerConfig
from evidencerag.core.chunking.structure import StructureChunkerConfig
from evidencerag.services.chunkers import chunker_spec
from evidencerag.services.index_build import build_index
from evidencerag.settings import Settings

CHUNK_TOKENS = 256
OVERLAP_TOKENS = 32


async def main(collection: str) -> None:
    settings = Settings()
    pool = create_pool(settings.database_url)
    await pool.open(wait=True)
    try:
        async with pool.connection() as conn:
            found = await collections_repo.get_by_name(conn, collection)
        if found is None:
            raise SystemExit(f"no collection named {collection!r}")
        embedder, tokenizer = make_embedder_pair(settings.embedder)
        for cls in (FixedChunkerConfig, StructureChunkerConfig):
            config = cls(chunk_tokens=CHUNK_TOKENS, overlap_tokens=OVERLAP_TOKENS)
            started = time.monotonic()
            out = await build_index(
                pool,
                collection_id=found.id,
                chunker=chunker_spec(config),
                tokenizer=tokenizer,
                embedder=CachedEmbedder(embedder, PgEmbeddingCache(pool)),
                activate=False,
            )
            print(
                f"{cls.__name__} build={out.build.id} status={out.build.status.value}"
                f" chunks={out.chunks} embedded={out.embedded} cache_hits={out.cache_hits}"
                f" seconds={time.monotonic() - started:.0f}"
            )
    finally:
        await pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--collection", required=True)
    asyncio.run(main(parser.parse_args().collection))
