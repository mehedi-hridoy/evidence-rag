"""ADR-0048 end to end on real Postgres: search by language, runs and chat.

The two-language world uses a scripted embedder: a chunk "en90" or "bn50" has cosine
similarity 0.90 or 0.50 to every query, so the ranking is known by hand.
"""

import dataclasses
import hashlib
import re
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import numpy.typing as npt
import pytest
from chat_helpers import (
    insert_config,
    new_conversation,
    read_events,
    running,
    scalar,
    send,
)
from fakes import FakeTokenizer, content_hash, fake_parser
from run_fixtures import make_world, question, run_async, windowed_chunker, write_golden

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage import index_builds
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.adapters.storage.vector_search import search_build, search_build_by_language
from evidencerag.core.embedding import EmbedKind
from evidencerag.core.evaluation.split import Split
from evidencerag.core.language import Language
from evidencerag.domain.index_build import IndexBuild
from evidencerag.domain.trace import Trace
from evidencerag.services import index_build as build_service
from evidencerag.services import runs

pytestmark = pytest.mark.integration

Vec = npt.NDArray[np.float32]

FLOOR: dict[str, Any] = {"language_floor": {"enabled": True}}
SIZES: dict[str, Any] = {"retrieval_k": 8, "budget_tokens": 4}
# ten English chunks above two Bangla ones
EN = [f"en{90 - i}" for i in range(10)]
BN = ["bn50 আয়", "bn40 ব্যয়"]


class ScriptedEmbedder(FakeEmbedder):
    """Query = the first axis; a passage "xxNN" has cosine NN/100 to it."""

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vec]:
        return [self._vector(kind, t) for t in texts]

    def _vector(self, kind: EmbedKind, text: str) -> Vec:
        v = np.zeros(self.dim, dtype=np.float32)
        match = re.match(r"[a-z]{2}(\d\d)", text)
        if kind == "query" or match is None:
            v[0] = 1.0
            return v
        cos = int(match.group(1)) / 100
        axis = 1 + int(hashlib.sha256(text.encode()).hexdigest(), 16) % (self.dim - 1)
        v[0], v[axis] = cos, np.sqrt(1 - cos * cos)
        return v


async def seed(
    pool: Pool,
    docs: Sequence[tuple[str, Language | None]],
    embedder: FakeEmbedder,
) -> tuple[UUID, IndexBuild]:
    """One document per text, one chunk per 10 characters."""
    async with pool.connection() as conn, conn.transaction():
        coll = await collections_repo.insert(conn, "floor")
        for i, (text, language) in enumerate(docs):
            stored = await documents_repo.insert_or_get(
                conn,
                collection_id=coll.id,
                filename=f"d{i:02d}.md",
                content_hash=content_hash(text),
                parsed=fake_parser(text.encode()),
                language="other",
            )
            await conn.execute(
                "UPDATE documents SET language = %s WHERE id = %s", (language, stored.id)
            )
    out = await build_service.build_index(
        pool,
        collection_id=coll.id,
        chunker=windowed_chunker(1),
        tokenizer=FakeTokenizer(),
        embedder=CachedEmbedder(embedder, PgEmbeddingCache(pool)),
        activate=True,
    )
    return coll.id, out.build


TWO_LANGUAGES: list[tuple[str, Language | None]] = [
    *((t, "en") for t in EN),
    *((t, "bn") for t in BN),
]


@pytest.mark.parametrize("k", [1, 2, 3, 7, 100])
def test_search_by_language(migrated_db_url: str, k: int) -> None:
    # "same_text_" is one chunk text in four documents of four labels: equal distances
    labels: list[Language | None] = ["en", "bn", "other", None]
    docs: list[tuple[str, Language | None]] = [
        (f"same_text_{language}_{i}tail", language) for language in labels for i in range(3)
    ]

    async def scenario(pool: Pool) -> None:
        _, build = await seed(pool, docs, FakeEmbedder())
        [query] = await FakeEmbedder().embed("query", ["same_text_"])
        async with pool.connection() as conn:
            everything = await search_build(conn, build=build, query=query, k=10_000)
            plain = await search_build(conn, build=build, query=query, k=k)
            got = await search_build_by_language(conn, build=build, query=query, k=k)
            cur = await conn.execute(
                "SELECT c.id, d.language FROM chunks c JOIN documents d ON d.id = c.document_id"
            )
            label = {row[0]: row[1] for row in await cur.fetchall()}
        assert [(x.hit.chunk_id, x.hit.score, x.hit.rank) for x in got[:k]] == [
            (h.chunk_id, h.score, h.rank) for h in plain
        ]
        assert [x.hit.rank for x in got] == list(range(1, len(got) + 1))
        assert all(x.language == label[x.hit.chunk_id] for x in got)
        for language in labels:
            want = [h.chunk_id for h in everything if label[h.chunk_id] == language][:k]
            assert [x.hit.chunk_id for x in got if x.language == language] == want
            assert want  # every label, NULL included, is present
        order = [h.chunk_id for h in everything]
        positions = [order.index(x.hit.chunk_id) for x in got]
        assert positions == sorted(positions)

    run_async(migrated_db_url, scenario)


def test_search_by_language_on_a_build_with_no_chunks(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> None:
        _, build = await seed(pool, TWO_LANGUAGES, FakeEmbedder())
        [query] = await FakeEmbedder().embed("query", ["q"])
        gone = dataclasses.replace(build, id=uuid.uuid4())
        async with pool.connection() as conn:
            assert await index_builds.get(conn, gone.id) is None
            assert await search_build_by_language(conn, build=gone, query=query, k=5) == []

    run_async(migrated_db_url, scenario)


async def traces_of_run(
    pool: Pool, build_id: UUID, golden: GoldenSet, body: dict[str, Any], embedder: FakeEmbedder
) -> list[tuple[Trace, str | None]]:
    rid = await runs.start_run(
        pool,
        build_id=build_id,
        config_body=body,
        golden=golden,
        split=Split.DEV,
        git_commit="c1",
    )
    out = await runs.execute_run(
        pool,
        run_id=rid,
        config_body=body,
        golden=golden,
        embedder=embedder,
        git_commit="c1",
    )
    assert out.status == "completed"
    found = []
    async with pool.connection() as conn:
        for _q, tid in await repo.done_items(conn, rid):
            trace = await repo.get_trace(conn, tid)
            assert trace is not None
            found.append((trace, await repo.get_det_hash(conn, tid)))
    return found


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    rows = [question(f"fa-{i:03d}", f"question {i}") for i in range(1, 6)]
    return load_golden(write_golden(tmp_path, rows))


def test_run_on_two_languages(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        _, build = await seed(pool, TWO_LANGUAGES, ScriptedEmbedder())
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT c.id, d.language FROM chunks c JOIN documents d ON d.id = c.document_id"
            )
            label = {row[0]: row[1] for row in await cur.fetchall()}
        plain = await traces_of_run(pool, build.id, golden, SIZES, ScriptedEmbedder())
        floored = await traces_of_run(
            pool, build.id, golden, {**SIZES, **FLOOR}, ScriptedEmbedder()
        )
        again = await traces_of_run(pool, build.id, golden, {**SIZES, **FLOOR}, ScriptedEmbedder())
        assert plain
        for (before, _), (after, _) in zip(plain, floored, strict=True):
            assert before.language_floor is None
            assert before.vector is not None and after.vector is not None
            assert after.vector.hits == before.vector.hits
            stage = after.language_floor
            assert stage is not None and after.ranked_hits() == stage.hits
            assert stage.languages == ("en",) * 3 + ("bn",) + ("en",) * 3 + ("bn",)
            assert stage.languages == tuple(label[h.chunk] for h in stage.hits)
            assert [h.rank for h in stage.hits] == list(range(1, 9))
            assert [h.score for h in stage.hits] == pytest.approx(
                [0.90, 0.89, 0.88, 0.50, 0.87, 0.86, 0.85, 0.40], abs=1e-6
            )
            assert before.context is not None and after.context is not None
            assert {label[c] for c in before.context.chunks} == {"en"}
            assert after.context.chunks == tuple(h.chunk for h in stage.hits[:4])
        assert [digest for _, digest in floored] == [digest for _, digest in again]

    run_async(migrated_db_url, scenario)


def test_run_on_one_language_keeps_the_vector_ranking(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        sizes = {"retrieval_k": 5, "budget_tokens": 3}
        plain = await traces_of_run(pool, world.build_id, golden, sizes, FakeEmbedder())
        floored = await traces_of_run(
            pool, world.build_id, golden, {**sizes, **FLOOR}, FakeEmbedder()
        )
        for (before, _), (after, _) in zip(plain, floored, strict=True):
            assert after.vector is not None and after.language_floor is not None
            assert after.language_floor.hits == after.vector.hits
            assert before.ranked_hits() == after.ranked_hits()
            assert before.context == after.context

    run_async(migrated_db_url, scenario)


def test_chat_context_follows_the_floored_ranking(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> UUID:
        collection_id, _ = await seed(pool, TWO_LANGUAGES, ScriptedEmbedder())
        return collection_id

    collection_id = run_async(migrated_db_url, scenario)
    config = insert_config(migrated_db_url, "floor", {"model": "fake-1", **SIZES, **FLOOR})
    with running(migrated_db_url, embedder=ScriptedEmbedder()) as srv:
        client = srv.client()
        conversation = new_conversation(client, collection_id, pipeline_config_id=str(config))
        generation = str(send(client, conversation, "How much?").json()["generation_id"])
        events = [f.event for f in read_events(client, generation)]
        assert "message.completed" in events and "generation.failed" not in events
        stages = scalar(
            migrated_db_url,
            "SELECT t.stages FROM generations g JOIN traces t ON t.id = g.trace_id WHERE g.id = %s",
            generation,
        )
        floored = [h["chunk"] for h in stages["language_floor"]["hits"]]
        assert stages["context"]["chunks"] == floored[:4]
        assert stages["language_floor"]["languages"][:4] == ["en", "en", "en", "bn"]
        assert floored != [h["chunk"] for h in stages["vector"]["hits"]]
        assert any(BN[0] in m.content for m in srv.llm.last_messages)
