"""Reading slices of ``documents.text`` must survive toasted multibyte text (#51).

PostgreSQL 18.2 raises ``invalid byte sequence for encoding "UTF8"`` when ``substr`` reads a
slice of a toasted, non-ASCII column value. Fixed in 18.3; the pinned image has been 18.7 since
#204. The ``''`` that adapter queries concatenate before slicing in SQL stays: it is harmless, and
a database container created before #204 keeps running 18.2 until it is recreated.
``chunk_texts`` slices in Python instead.
"""

from uuid import UUID

import pytest
from fakes import FakeTokenizer, content_hash, fake_parser
from run_fixtures import run_async, windowed_chunker

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.storage import build_content, chunks, traces
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.domain.retrieval import Hit
from evidencerag.services import index_build as build_svc

pytestmark = pytest.mark.integration

# Three-byte characters, large and repetitive enough to be stored compressed.
TEXT = "—" * 200_000
WINDOWS = 3  # chunks checked


def test_slices_of_compressed_multibyte_text(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> None:
        async with pool.connection() as conn, conn.transaction():
            coll = await collections_repo.insert(conn, "c", owner=None)
            await documents_repo.insert_or_get(
                conn,
                collection_id=coll.id,
                filename="a.md",
                content_hash=content_hash(TEXT),
                parsed=fake_parser(TEXT.encode()),
                language="en",
            )
        out = await build_svc.build_index(
            pool,
            collection_id=coll.id,
            chunker=windowed_chunker(),
            tokenizer=FakeTokenizer(),
            embedder=CachedEmbedder(FakeEmbedder(), PgEmbeddingCache(pool)),
            activate=False,
        )
        async with pool.connection() as conn:
            cur = await conn.execute("SELECT pg_column_compression(text), id FROM documents")
            row = await cur.fetchone()
            assert row is not None and row[0] is not None  # compressed, hence toasted
            document_id: UUID = row[1]
            cur = await conn.execute(
                "SELECT id FROM chunks WHERE build_id = %s ORDER BY ord LIMIT %s",
                (out.build.id, WINDOWS),
            )
            ids = [r[0] for r in await cur.fetchall()]

            every = await build_content.chunk_texts(conn, out.build.id)
            assert [t for _, t in every[:WINDOWS]] == ["—" * 10] * WINDOWS
            some = await build_content.texts_of_chunks(conn, ids)
            assert list(some.values()) == ["—" * 10] * WINDOWS
            hits = [Hit(chunk_id=i, rank=r, score=1.0) for r, i in enumerate(ids, start=1)]
            assert [c.text for c in await chunks.load_context(conn, hits)] == ["—" * 10] * WINDOWS
            infos = await traces.chunk_infos(conn, ids)
            assert [i.preview for i in infos.values()] == ["—" * 10] * WINDOWS
            passage = await documents_repo.get_passage(conn, document_id, 100, 110, 5)
            assert passage is not None
            assert (passage.before, passage.text, passage.after) == ("—" * 5, "—" * 10, "—" * 5)

    run_async(migrated_db_url, scenario)
