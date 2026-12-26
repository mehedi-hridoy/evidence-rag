import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fakes import FakeTokenizer, content_hash, fake_chunker, fake_parser

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage import index_builds as builds_repo
from evidencerag.adapters.storage.db import Pool, create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.domain.index_build import BuildStatus
from evidencerag.services import index_build as svc
from evidencerag.services.errors import (
    BuildNotFound,
    BuildNotReady,
    CollectionEmpty,
    IndexBuildFailed,
)

pytestmark = pytest.mark.integration


class FailingEmbedder(FakeEmbedder):
    """Raises on the k-th embed() call (1-based)."""

    def __init__(self, fail_on: int) -> None:
        super().__init__()
        self.fail_on = fail_on

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        if self.calls + 1 == self.fail_on:
            self.calls += 1
            raise RuntimeError("model exploded")
        return await super().embed(kind, texts)


class GatedEmbedder(FakeEmbedder):
    """Blocks inside embed() until released, so a second builder can run meanwhile."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        self.entered.set()
        await self.release.wait()
        return await super().embed(kind, texts)


async def _seed(pool: Pool, texts: Sequence[str]) -> UUID:
    async with pool.connection() as conn, conn.transaction():
        coll = await collections_repo.insert(conn, "c", owner=None)
        for t in texts:
            await documents_repo.insert_or_get(
                conn,
                collection_id=coll.id,
                filename=f"{content_hash(t)[:6]}.md",
                content_hash=content_hash(t),
                parsed=fake_parser(t.encode()),
                language="en",
            )
    return coll.id


async def _scalar(pool: Pool, query: str, *params: Any) -> Any:
    async with pool.connection() as conn:
        cur = await conn.execute(query, params)  # type: ignore[arg-type]
        row = await cur.fetchone()
        return row[0] if row else None


def _run(url: str, scenario: Callable[[Pool], Awaitable[None]]) -> None:
    async def main() -> None:
        pool = create_pool(url)
        await pool.open()
        try:
            await scenario(pool)
        finally:
            await pool.close()

    asyncio.run(main())


def _embedder(pool: Pool, inner: FakeEmbedder | None = None) -> tuple[FakeEmbedder, CachedEmbedder]:
    fake = inner or FakeEmbedder()
    return fake, CachedEmbedder(fake, PgEmbeddingCache(pool))


def test_build_stores_chunks_activates_and_rerun_makes_zero_model_calls(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        texts = ["alpha beta gamma delta", "unicode: héllo wörld ✓ more text"]
        cid = await _seed(pool, texts)
        fake, emb = _embedder(pool)
        tok = FakeTokenizer()
        chunker = fake_chunker(10)
        first = await svc.build_index(
            pool, collection_id=cid, chunker=chunker, tokenizer=tok, embedder=emb, activate=True
        )
        # "alpha beta gamma delta" = 22 chars -> 3 chunks; the second text is 32 chars -> 4.
        assert first.created and first.chunks == 7
        assert first.build.status is BuildStatus.READY
        assert first.embedded + first.cache_hits == 7
        assert (
            await _scalar(pool, "SELECT count(*) FROM chunks WHERE build_id = %s", first.build.id)
            == 7
        )
        assert (
            await _scalar(pool, "SELECT active_build_id FROM collections WHERE id = %s", cid)
            == first.build.id
        )
        # every chunk text_hash joins to an embedding
        assert (
            await _scalar(
                pool,
                "SELECT count(*) FROM chunks c JOIN embeddings e ON e.text_hash = c.text_hash"
                " WHERE c.build_id = %s",
                first.build.id,
            )
            == 7
        )
        assert (
            await _scalar(pool, "SELECT environment FROM index_builds WHERE id=%s", first.build.id)
        )["libraries"]
        calls, tok_calls = fake.calls, tok.calls
        # -1 means never analysed; the planner needs real counts once the build is live (#214)
        for table, rows in (("chunks", 7), ("embeddings", first.embedded)):
            assert (
                await _scalar(
                    pool, "SELECT reltuples::int FROM pg_class WHERE oid = %s::regclass", table
                )
                == rows
            )

        again = await svc.build_index(
            pool, collection_id=cid, chunker=chunker, tokenizer=tok, embedder=emb, activate=True
        )
        assert not again.created and again.build.id == first.build.id
        assert fake.calls == calls and tok.calls == tok_calls
        assert await _scalar(pool, "SELECT count(*) FROM index_builds") == 1

    _run(migrated_db_url, scenario)


def test_changed_doc_embeds_only_new_text_and_changed_config_keeps_old_build(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["0123456789"])
        fake, emb = _embedder(pool)
        tok = FakeTokenizer()
        b1 = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(10),
            tokenizer=tok,
            embedder=emb,
            activate=True,
        )
        await _seed_more(pool, cid, "abcdefghij")
        b2 = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(10),
            tokenizer=tok,
            embedder=emb,
            activate=False,
        )
        assert b2.created and b2.build.id != b1.build.id
        assert (b2.embedded, b2.cache_hits) == (1, 1)  # only the new document's text
        b3 = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(5),
            tokenizer=tok,
            embedder=emb,
            activate=False,
        )
        assert b3.created and b3.build.id not in {b1.build.id, b2.build.id}
        # activate=False left the first build active; old build untouched
        assert (
            await _scalar(pool, "SELECT active_build_id FROM collections WHERE id = %s", cid)
            == b1.build.id
        )
        assert (
            await _scalar(pool, "SELECT count(*) FROM chunks WHERE build_id = %s", b1.build.id) == 1
        )

    _run(migrated_db_url, scenario)


async def _seed_more(pool: Pool, cid: UUID, text: str) -> None:
    async with pool.connection() as conn, conn.transaction():
        await documents_repo.insert_or_get(
            conn,
            collection_id=cid,
            filename="more.md",
            content_hash=content_hash(text),
            parsed=fake_parser(text.encode()),
            language="en",
        )


def test_failure_mid_embedding_leaves_failed_build_no_active_and_retry_resumes(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        # 130 distinct 1-char-window... use size 1 over distinct strings: 3 batches of <=64.
        text = "".join(chr(0x4E00 + i) for i in range(130))
        cid = await _seed(pool, [text])
        failing, emb = _embedder(pool, FailingEmbedder(fail_on=2))
        with pytest.raises(IndexBuildFailed) as info:
            await svc.build_index(
                pool,
                collection_id=cid,
                chunker=fake_chunker(1),
                tokenizer=FakeTokenizer(),
                embedder=emb,
                activate=True,
            )
        assert isinstance(info.value.__cause__, RuntimeError)
        assert await _scalar(pool, "SELECT status FROM index_builds") == "failed"
        assert await _scalar(pool, "SELECT count(*) FROM chunks") == 0
        assert await _scalar(pool, "SELECT active_build_id FROM collections") is None
        assert await _scalar(pool, "SELECT count(*) FROM embeddings") == 64  # batch 1 survived
        fake, emb2 = _embedder(pool)
        retry = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(1),
            tokenizer=FakeTokenizer(),
            embedder=emb2,
            activate=True,
        )
        assert retry.created and (retry.embedded, retry.cache_hits) == (66, 64)
        assert await _scalar(pool, "SELECT count(*) FROM index_builds") == 2  # failed one kept

    _run(migrated_db_url, scenario)


def test_activation_is_atomic_with_ready(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["0123456789abc"])
        fake, emb = _embedder(pool)
        prev = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(10),
            tokenizer=FakeTokenizer(),
            embedder=emb,
            activate=True,
        )
        await _seed_more(pool, cid, "second document")

        async def boom(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("activation failed")

        monkeypatch.setattr(builds_repo, "set_active", boom)
        with pytest.raises(IndexBuildFailed):
            await svc.build_index(
                pool,
                collection_id=cid,
                chunker=fake_chunker(10),
                tokenizer=FakeTokenizer(),
                embedder=emb,
                activate=True,
            )
        # Tx B rolled back as a unit: no chunks, no ready, previous build still active.
        assert await _scalar(pool, "SELECT count(*) FROM index_builds WHERE status='ready'") == 1
        assert (
            await _scalar(pool, "SELECT count(*) FROM chunks WHERE build_id <> %s", prev.build.id)
            == 0
        )
        assert (
            await _scalar(pool, "SELECT active_build_id FROM collections WHERE id = %s", cid)
            == prev.build.id
        )

    _run(migrated_db_url, scenario)


def test_concurrent_same_identity_gives_one_row_and_no_duplicate_work(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["0123456789abcdefghij"])
        gated = GatedEmbedder()
        _, emb1 = _embedder(pool, gated)
        second_fake, emb2 = _embedder(pool)
        t1 = asyncio.create_task(
            svc.build_index(
                pool,
                collection_id=cid,
                chunker=fake_chunker(10),
                tokenizer=FakeTokenizer(),
                embedder=emb1,
                activate=True,
            )
        )
        await gated.entered.wait()
        o2 = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(10),
            tokenizer=FakeTokenizer(),
            embedder=emb2,
            activate=True,
        )
        assert not o2.created and o2.build.status is BuildStatus.BUILDING
        assert second_fake.calls == 0
        gated.release.set()
        o1 = await t1
        assert o1.created and o1.build.id == o2.build.id
        assert await _scalar(pool, "SELECT count(*) FROM index_builds") == 1

    _run(migrated_db_url, scenario)


def test_stale_building_row_is_failed_and_rebuilt(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["0123456789"])
        fake, emb = _embedder(pool)
        # Pre-insert the identity a real build would use, with no lock holder (dead builder).
        ident = svc.embedder_identity(emb)
        from evidencerag.domain.index_build import config_hash, doc_set_hash

        chunker = fake_chunker(10)
        async with pool.connection() as conn, conn.transaction():
            members = await documents_repo.lock_members(conn, cid)
            stale = await builds_repo.start(
                conn,
                collection_id=cid,
                doc_set_hash=doc_set_hash((m.content_hash, m.parser_version) for m in members),
                config_hash=config_hash(chunker, ident),
                chunker_config=chunker.config(),
                embed_model=ident.model,
                embed_revision=ident.revision,
                environment={},
            )
            await builds_repo.add_documents(conn, stale.id, [m.id for m in members])
        out = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=chunker,
            tokenizer=FakeTokenizer(),
            embedder=emb,
            activate=True,
        )
        assert out.created and out.build.id != stale.id
        assert (
            await _scalar(pool, "SELECT status FROM index_builds WHERE id = %s", stale.id)
            == "failed"
        )

    _run(migrated_db_url, scenario)


def test_empty_collection_doc_with_zero_chunks_and_activate_errors(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> None:
        async with pool.connection() as conn:
            empty = await collections_repo.insert(conn, "empty", owner=None)
        _, emb = _embedder(pool)
        with pytest.raises(CollectionEmpty):
            await svc.build_index(
                pool,
                collection_id=empty.id,
                chunker=fake_chunker(),
                tokenizer=FakeTokenizer(),
                embedder=emb,
                activate=True,
            )
        cid = await _seed(pool, ["x"])

        def no_chunks_spec() -> Any:
            spec = fake_chunker()
            return type(spec)(name="none", version="1", params={}, fn=lambda **_: [])

        out = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=no_chunks_spec(),
            tokenizer=FakeTokenizer(),
            embedder=emb,
            activate=True,
        )
        assert out.chunks == 0 and out.build.status is BuildStatus.READY
        assert await _scalar(pool, "SELECT count(*) FROM index_build_documents") == 1
        with pytest.raises(BuildNotFound):
            await svc.activate_build(pool, collection_id=cid, build_id=UUID(int=1))

    _run(migrated_db_url, scenario)


def test_activate_build_rejects_non_ready_and_documents_are_protected(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        cid = await _seed(pool, ["0123456789"])
        _, emb = _embedder(pool)
        with pytest.raises(IndexBuildFailed):
            await svc.build_index(
                pool,
                collection_id=cid,
                chunker=fake_chunker(10),
                tokenizer=FakeTokenizer(),
                embedder=_embedder(pool, FailingEmbedder(1))[1],
                activate=True,
            )
        failed_id = await _scalar(pool, "SELECT id FROM index_builds")
        with pytest.raises(BuildNotReady):
            await svc.activate_build(pool, collection_id=cid, build_id=failed_id)
        ok = await svc.build_index(
            pool,
            collection_id=cid,
            chunker=fake_chunker(10),
            tokenizer=FakeTokenizer(),
            embedder=emb,
            activate=False,
        )
        await svc.activate_build(pool, collection_id=cid, build_id=ok.build.id)
        assert (
            await _scalar(pool, "SELECT active_build_id FROM collections WHERE id = %s", cid)
            == ok.build.id
        )
        with pytest.raises(psycopg.errors.IntegrityError):  # ready build is immutable
            async with pool.connection() as conn:
                await conn.execute("DELETE FROM chunks WHERE build_id = %s", (ok.build.id,))

    _run(migrated_db_url, scenario)
