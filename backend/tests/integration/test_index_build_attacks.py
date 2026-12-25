"""QA break-it tests for the #42 index-build service."""

import asyncio
from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest
from fakes import FakeTokenizer, content_hash, fake_chunker, fake_parser
from test_index_build_service import GatedEmbedder, _embedder, _run, _scalar, _seed

from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import ChunkerSpec
from evidencerag.services import index_build as svc
from evidencerag.services.errors import BuildNotFound

pytestmark = pytest.mark.integration

AWKWARD = "a\tb\\c\nd\\N \\. \r\n   \"q\" 'x'"


def _heading_chunker(heading: str) -> ChunkerSpec:
    def fn(
        *,
        document_id: DocumentId,
        text: str,
        sections: Sequence[Section],
        tokens: Sequence[tuple[int, int]],
    ) -> list[Chunk]:
        return [
            Chunk(
                document_id=document_id,
                ord=0,
                start=0,
                end=len(text),
                token_count=1,
                heading_path=(heading, "x"),
                text=text,
            )
        ]

    return ChunkerSpec(name="heading", version="1", params={}, fn=fn)


def test_copy_round_trips_awkward_heading_path(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["hello world"])
        _, emb = _embedder(pool)
        out = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=_heading_chunker(AWKWARD),
            tokenizer=FakeTokenizer(),
            embedder=emb,
            activate=False,
        )
        hp = await _scalar(
            pool, "SELECT heading_path FROM chunks WHERE build_id = %s", out.build.id
        )
        assert hp == [AWKWARD, "x"]

    _run(migrated_db_url, scenario)


def test_cancelled_build_releases_advisory_lock_and_does_not_strand_building_row(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["0123456789abcdefghij"])
        gated = GatedEmbedder()
        _, emb = _embedder(pool, gated)
        task = asyncio.create_task(
            svc.build_index(
                pool,
                collection_id=cid,
                chunker=fake_chunker(10),
                tokenizer=FakeTokenizer(),
                embedder=emb,
                activate=True,
            )
        )
        await gated.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        locks = await _scalar(
            pool,
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted "
            "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
        )
        assert locks == 0, "session advisory lock leaked back into the pool"
        status = await _scalar(pool, "SELECT status FROM index_builds")
        assert status != "building"

    _run(migrated_db_url, scenario)


def test_document_added_mid_build_is_not_in_that_build_and_next_build_is_new(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["0123456789abcdefghij"])
        gated = GatedEmbedder()
        _, emb = _embedder(pool, gated)
        task = asyncio.create_task(
            svc.build_index(
                pool,
                collection_id=cid,
                chunker=fake_chunker(10),
                tokenizer=FakeTokenizer(),
                embedder=emb,
                activate=True,
            )
        )
        await gated.entered.wait()
        t = "a brand new document"
        async with pool.connection() as conn, conn.transaction():
            await documents_repo.insert_or_get(
                conn,
                collection_id=cid,
                filename="new.md",
                content_hash=content_hash(t),
                parsed=fake_parser(t.encode()),
                language="en",
            )
        gated.release.set()
        first = await task
        n_docs = await _scalar(
            pool, "SELECT count(*) FROM index_build_documents WHERE build_id = %s", first.build.id
        )
        assert n_docs == 1
        _, emb2 = _embedder(pool)
        second = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(10),
            tokenizer=FakeTokenizer(),
            embedder=emb2,
            activate=False,
        )
        assert second.created and second.build.id != first.build.id
        assert second.build.doc_set_hash != first.build.doc_set_hash

    _run(migrated_db_url, scenario)


def test_activate_build_from_another_collection_is_rejected(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> None:
        a = await _seed(pool, ["0123456789"])
        async with pool.connection() as conn, conn.transaction():
            b: Any = (await collections_repo.insert(conn, "other", owner=None)).id
        _, emb = _embedder(pool)
        out = await svc.build_index(
            pool,
            collection_id=a,
            chunker=fake_chunker(10),
            tokenizer=FakeTokenizer(),
            embedder=emb,
            activate=False,
        )
        with pytest.raises(BuildNotFound):
            await svc.activate_build(pool, collection_id=UUID(str(b)), build_id=out.build.id)
        assert await _scalar(pool, "SELECT active_build_id FROM collections WHERE id=%s", b) is None

    _run(migrated_db_url, scenario)
