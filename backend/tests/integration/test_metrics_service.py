"""WB-2: metrics from stored traces only, hand-computed (ADR-0028 §7).

World (run_fixtures): doc a.md = chunks a0..a3, doc b.md = chunks b0, b1; every chunk is 10
characters and 300 tokens, so a budget B admits floor(B / 300) chunks of the ranking:
B=500 -> 1 chunk, B=1000 -> 3, B=2000 and B=4000 -> all 6 (1800 tokens).
Budget fill = tokens used / B: 300/500 = 0.6, 900/1000 = 0.9, 1800/2000 = 0.9, 1800/4000 = 0.45.

Questions and their traces' rankings (hits are stored in rank order):
* q1 (direct) gold = a1 (a.md 10..20).            ranking a0 a1 a2 b0 a3 b1
* q2 (multi)  gold = a2 (a.md 20..30), b1 (b.md 10..20).  ranking a2 a0 b1 b0 a1 a3
* q3 unanswerable: gold metrics are NULL, budget fill still defined. ranking a0 a1 a2 a3 b0 b1
* q4 (condition) gold = "0001beta__" = a.md 6..16: 4 chars in a0, 6 in a1 (cov(a1) = 0.6).
                                                   ranking a1 a0 b0 b1 a2 a3
Expected (budget, theta) -> value, "*" = every value of that axis:
* q1 recall/hit: B500 -> 0 (only a0 fits); B>=1000 -> 1 (a1 within first 3). MRR@10 = 1/2.
* q2 recall: B500 -> 0.5 (a2 only), B>=1000 -> 1.0 (a2, a0, b1 fit). hit = 1 always. MRR = 1.
* q4 recall at B500 ({a1}, cov 0.6): theta .3 -> 1, .5 -> 1, .7 -> 0; B>=1000 -> union a1+a0 = 1.0
  -> 1. hit follows recall > 0. MRR: a1 alone covers 0.6 -> 1 for theta .3/.5; for theta .7
  neither a1 (0.6) nor a0 (0.4) suffices alone and nothing else covers -> 0.
"""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.domain.ids import IndexBuildId
from evidencerag.domain.trace import ContextStage, Hit, Trace, VectorStage
from evidencerag.services import metrics
from evidencerag.services.errors import GoldenEvidenceError, RunMismatch

pytestmark = pytest.mark.integration

RANKINGS = {
    "fa-001": ["a0", "a1", "a2", "b0", "a3", "b1"],
    "fa-002": ["a2", "a0", "b1", "b0", "a1", "a3"],
    "fa-003": ["a0", "a1", "a2", "a3", "b0", "b1"],
    "fa-004": ["a1", "a0", "b0", "b1", "a2", "a3"],
}
ROWS_PER_TRACE = 4 + 12 + 12 + 3  # budget_fill, recall, hit, mrr
FILL = {500: 0.6, 1000: 0.9, 2000: 0.9, 4000: 0.45}


def golden_rows() -> list[dict[str, Any]]:
    return [
        question("fa-001", "q one", "direct", [("a.md", "beta__0002")]),
        question(
            "fa-002", "q two", "multi_passage", [("a.md", "gamma_0003"), ("b.md", "yank__0002")]
        ),
        question("fa-003", "q three", "unanswerable"),
        question("fa-004", "q four", "condition", [("a.md", "0001beta__")]),
    ]


async def seed_run(pool: Pool, golden: GoldenSet) -> tuple[UUID, dict[str, UUID]]:
    world = await make_world(pool, tokens_per_chunk=300)
    async with pool.connection() as conn:
        rid = await repo.create_run(
            conn,
            build_id=IndexBuildId(world.build_id),
            config_hash="h",
            dataset=golden.dataset,
            dataset_version=golden.version,
            split="dev",
            git_commit="c",
            environment={},
            questions=[q for q in golden.questions if q.id in RANKINGS],
        )
        trace_ids: dict[str, UUID] = {}
        for qid, ranking in RANKINGS.items():
            ids = [world.chunk[c] for c in ranking]
            trace = Trace(
                origin="eval",
                build_id=IndexBuildId(world.build_id),
                config_hash="h",
                query=qid,
                vector=VectorStage(
                    hits=tuple(
                        Hit(chunk=c, rank=i + 1, score=1.0 - i / 10) for i, c in enumerate(ids)
                    ),
                    ms=1.0,
                ),
                context=ContextStage(chunks=(), history_turns=0, dropped_turns=0, tokens=0),
            )
            trace_ids[qid] = await repo.complete_item(conn, rid, qid, trace)
    return rid, trace_ids


async def read_values(
    pool: Pool, rid: UUID
) -> dict[tuple[str, str, int | None, float | None], float | None]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT i.question_id, m.metric, (m.params->>'budget')::int,"
            " (m.params->>'theta')::float, (m.params->>'k')::int, m.value FROM metric_values m"
            " JOIN run_items i ON i.trace_id = m.trace_id WHERE i.run_id = %s",
            (rid,),
        )
        out: dict[tuple[str, str, int | None, float | None], float | None] = {}
        for q, name, budget, theta, k, value in await cur.fetchall():
            out[(q, name, budget if budget is not None else k, theta)] = value
        return out


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    return load_golden(write_golden(tmp_path, golden_rows()))


def expected() -> dict[tuple[str, str, int | None, float | None], float | None]:
    exp: dict[tuple[str, str, int | None, float | None], float | None] = {}
    thetas = (0.3, 0.5, 0.7)
    for q in RANKINGS:
        for b, f in FILL.items():
            exp[(q, "budget_fill", b, None)] = f
    for b in FILL:
        for t in thetas:
            # recall (hit follows below); None = not applicable (unanswerable q3)
            exp[("fa-001", "recall_at_budget", b, t)] = 0.0 if b == 500 else 1.0
            exp[("fa-002", "recall_at_budget", b, t)] = 0.5 if b == 500 else 1.0
            exp[("fa-003", "recall_at_budget", b, t)] = None
            exp[("fa-004", "recall_at_budget", b, t)] = 0.0 if (b == 500 and t == 0.7) else 1.0
    for (q, name, b, t), v in list(exp.items()):
        if name == "recall_at_budget":
            exp[(q, "hit_at_budget", b, t)] = None if v is None else float(v > 0)
    for t in thetas:
        exp[("fa-001", "mrr_at_k", 10, t)] = 0.5
        exp[("fa-002", "mrr_at_k", 10, t)] = 1.0
        exp[("fa-003", "mrr_at_k", 10, t)] = None
        exp[("fa-004", "mrr_at_k", 10, t)] = 0.0 if t == 0.7 else 1.0
    return exp


def test_metrics_match_hand_computed_values(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed_run(pool, golden)
        out = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert (out.traces, out.skipped) == (4, 0)
        assert out.written == 4 * ROWS_PER_TRACE and out.existing == 0
        got = await read_values(pool, rid)
        want = expected()
        assert len(want) == 4 * ROWS_PER_TRACE
        assert got.keys() == want.keys()
        for key, value in want.items():
            assert got[key] == pytest.approx(value), key

    run_async(migrated_db_url, scenario)


def test_recompute_is_idempotent_and_backfill_restores_deleted_rows(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed_run(pool, golden)
        await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        before = await read_values(pool, rid)
        again = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert again.written == 0 and again.existing == 4 * ROWS_PER_TRACE
        assert await read_values(pool, rid) == before

        async with pool.connection() as conn:
            cur = await conn.execute("DELETE FROM metric_values WHERE metric = 'mrr_at_k'")
            assert cur.rowcount == 12
        outcomes, unmatched = await metrics.backfill_metrics(pool, golden_sets=[golden])
        assert unmatched == [] and [o.written for o in outcomes] == [12]
        assert await read_values(pool, rid) == before

    run_async(migrated_db_url, scenario)


def test_new_metric_version_adds_rows_beside_the_old_ones(
    migrated_db_url: str, golden: GoldenSet, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed_run(pool, golden)
        await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        monkeypatch.setattr(rm, "METRIC_VERSION", rm.METRIC_VERSION + 1)
        out = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert out.written == 4 * ROWS_PER_TRACE
        async with pool.connection() as conn:
            cur = await conn.execute("SELECT count(*) FROM metric_values")
            row = await cur.fetchone()
            assert row is not None and row[0] == 8 * ROWS_PER_TRACE

    run_async(migrated_db_url, scenario)


def test_golden_version_mismatch_and_unmatched_backfill(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed_run(pool, golden)
        v2 = GoldenSet(dataset="fa", version="v2", questions=golden.questions)
        with pytest.raises(RunMismatch):
            await metrics.compute_run_metrics(pool, run_id=rid, golden=v2)
        outcomes, unmatched = await metrics.backfill_metrics(pool, golden_sets=[v2])
        assert outcomes == [] and unmatched == [rid]
        assert await read_values(pool, rid) == {}

    run_async(migrated_db_url, scenario)


def test_unresolvable_gold_fails_loudly_and_writes_nothing(
    migrated_db_url: str, tmp_path: Path
) -> None:
    rows = golden_rows()
    rows[0] = question("fa-001", "q one", "direct", [("a.md", "not in the document")])
    bad = load_golden(write_golden(tmp_path, rows))

    async def scenario(pool: Pool) -> None:
        rid, _ = await seed_run(pool, bad)
        with pytest.raises(GoldenEvidenceError, match="fa-001"):
            await metrics.compute_run_metrics(pool, run_id=rid, golden=bad)
        assert await read_values(pool, rid) == {}

    run_async(migrated_db_url, scenario)
