"""ADR-0034/0035 end to end on real Postgres: hybrid runs and chat write vector, bm25, fused."""

import asyncio
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from chat_helpers import (
    insert_config,
    new_conversation,
    read_events,
    running,
    scalar,
    seed_index,
    send,
)
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.rerankers.fake import FakeReranker
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation.split import Split
from evidencerag.domain.retrieval import Reranker
from evidencerag.services import metrics, runs
from evidencerag.services.lexical_index import LexicalIndexCache

pytestmark = pytest.mark.integration

HYBRID: dict[str, Any] = {"retriever": "hybrid", "retrieval_k": 4, "budget_tokens": 3}


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    # "alpha" only occurs in chunk a0 ("alpha_0001"): BM25 returns exactly that chunk
    rows = [question(f"fa-{i:03d}", "alpha") for i in range(1, 6)]
    return load_golden(write_golden(tmp_path, rows))


async def do_run(
    pool: Pool,
    build_id: UUID,
    golden: GoldenSet,
    body: dict[str, Any],
    reranker: Reranker | None = None,
) -> UUID:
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
        embedder=FakeEmbedder(),
        git_commit="c1",
        reranker=reranker,
    )
    assert out.status == "completed"
    return rid


def test_hybrid_run_writes_three_stages_and_is_deterministic(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        r1 = await do_run(pool, world.build_id, golden, HYBRID)
        r2 = await do_run(pool, world.build_id, golden, HYBRID)
        async with pool.connection() as conn:
            run = await repo.get_run(conn, r1)
            assert run is not None and run.environment["tokenizer_version"] == 2
            hashes: dict[UUID, list[str | None]] = {r1: [], r2: []}
            for rid in (r1, r2):
                for _q, tid in await repo.done_items(conn, rid):
                    hashes[rid].append(await repo.get_det_hash(conn, tid))
                    t = await repo.get_trace(conn, tid)
                    assert t is not None
                    assert t.vector is not None and t.bm25 is not None and t.fused is not None
                    assert t.bm25.tokenizer_version == 2
                    assert [h.chunk for h in t.bm25.hits] == [world.chunk["a0"]]
                    assert len(t.vector.hits) == 6  # vector_k = 50 > 6 chunks
                    # fused: a0 is rank 1 in bm25 and somewhere in vector, so it leads the
                    # fusion unless vector rank 1 is another chunk with 1/61 alone (< a0's sum)
                    assert t.fused.hits[0].chunk == world.chunk["a0"]
                    assert [h.rank for h in t.fused.hits] == [1, 2, 3, 4]  # retrieval_k = 4
                    assert t.context is not None
                    assert t.context.chunks == tuple(h.chunk for h in t.fused.hits[:3])
            assert hashes[r1] == hashes[r2] and len(set(hashes[r1])) == 1  # EVAL-13
        # metrics score the fused ranking: every trace is scored, none skipped
        out = await metrics.compute_run_metrics(pool, run_id=r1, golden=golden)
        assert out.skipped == 0 and out.traces == 3

    run_async(migrated_db_url, scenario)


def test_bm25_only_run_has_no_vector_stage_and_is_scored(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await do_run(pool, world.build_id, golden, {"retriever": "bm25", "budget_tokens": 3})
        async with pool.connection() as conn:
            [(_, tid), *_] = await repo.done_items(conn, rid)
            t = await repo.get_trace(conn, tid)
            assert t is not None and t.vector is None and t.fused is None and t.bm25 is not None
            assert t.ranked_hits() == t.bm25.hits
        out = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert out.skipped == 0 and out.written > 0

    run_async(migrated_db_url, scenario)


def test_run_honours_rerank_and_records_stage(migrated_db_url: str, golden: GoldenSet) -> None:
    body = {**HYBRID, "rerank": {"enabled": True, "top_n": 3}}

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await do_run(pool, world.build_id, golden, body, FakeReranker())
        async with pool.connection() as conn:
            for _q, tid in await repo.done_items(conn, rid):
                t = await repo.get_trace(conn, tid)
                assert t is not None and t.fused is not None and t.rerank is not None
                assert t.rerank.inputs == t.fused.hits
                # top_n = 3 of 4: all four survive, the 4th (tail) stays last and unchanged
                assert len(t.rerank.hits) == 4 and t.ranked_hits() == t.rerank.hits
                assert t.rerank.hits[3] == t.fused.hits[3]
                assert {h.chunk for h in t.rerank.hits} == {h.chunk for h in t.fused.hits}
                assert t.context is not None
                assert t.context.chunks == tuple(h.chunk for h in t.rerank.hits[:3])
        with pytest.raises(ValueError, match="no reranker"):
            await do_run(pool, world.build_id, golden, body)

    run_async(migrated_db_url, scenario)


def test_cache_builds_once_under_concurrent_get(migrated_db_url: str) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        cache = LexicalIndexCache()

        async def get() -> object:
            async with pool.connection() as conn:
                return await cache.get(conn, world.build_id, "none")

        got = await asyncio.gather(*(get() for _ in range(8)))
        assert all(g is got[0] for g in got)
        assert got[0].n_docs == 6  # type: ignore[attr-defined]

    run_async(migrated_db_url, scenario)


@pytest.mark.parametrize("retriever", ["bm25", "hybrid"])
def test_chat_with_bm25_or_hybrid_streams_with_citations(
    migrated_db_url: str, retriever: str
) -> None:
    coll = seed_index(migrated_db_url)
    cfg = insert_config(migrated_db_url, "lex", {"model": "fake-1", "retriever": retriever})
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll, pipeline_config_id=str(cfg))
        gid = str(send(client, conv, "How do path parameters work?").json()["generation_id"])
        frames = read_events(client, gid)
        assert frames[-1].event != "error"
        assert any(f.event == "message.completed" for f in frames)
        stages = scalar(
            migrated_db_url,
            "SELECT string_agg(k, ',' ORDER BY k) FROM generations g JOIN traces t"
            " ON t.id = g.trace_id, jsonb_object_keys(t.stages) k WHERE g.id = %s",
            gid,
        )
        want = (
            "bm25,context,fused,generate,vector,verify"
            if retriever == "hybrid"
            else "bm25,context,generate,verify"
        )
        assert stages == want
