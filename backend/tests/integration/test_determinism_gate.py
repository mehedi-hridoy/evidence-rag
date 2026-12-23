"""Phase 2 gate (EVAL-13, #51): the same config reproduces its traces exactly.

One fresh run and one run that is killed after ``KILL_AFTER`` items and resumed must store
identical traces for every question: same ranked hits, same scores (exact float equality),
same context. Only the fields in ``TIMING_KEYS`` are dropped. The comparison is on the stored
``stages`` JSON itself, not on ``det_hash``, so a new nondeterministic field in a trace makes
this test fail instead of being hidden by the hash's key-pattern rule.

``-m model`` runs the same gate with the real e5 embedder.
"""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.embedding import Embedder, EmbedKind, Vector
from evidencerag.core.evaluation.split import Split
from evidencerag.services import runs

COMMIT = "determinism-gate"
KILL_AFTER = 3
# Every non-reproducible field a retrieval-only eval trace may carry. Anything else that
# differs between the two runs is a bug, so extend this set only for a real timing field.
TIMING_KEYS = frozenset({"ms"})

CONFIGS: dict[str, dict[str, Any]] = {
    "vector": {"retrieval_k": 4, "budget_tokens": 3},
    "hybrid": {"retriever": "hybrid", "retrieval_k": 4, "budget_tokens": 3},
}


class Crash(BaseException):  # not an Exception: simulates the process being killed
    pass


class CrashingEmbedder:
    """Delegates to ``inner``; the ``crash_on``-th embed call (1-based) kills the runner."""

    def __init__(self, inner: Embedder, crash_on: int) -> None:
        self._inner = inner
        self._crash_on = crash_on
        self._seen = 0
        self.model_id = inner.model_id
        self.revision = inner.revision
        self.dim = inner.dim
        self.max_seq_length = inner.max_seq_length
        self.prefixes = inner.prefixes
        self.model_input = inner.model_input

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        self._seen += 1
        if self._seen == self._crash_on:
            raise Crash
        return await self._inner.embed(kind, texts)


def strip_timings(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: strip_timings(v) for k, v in value.items() if k not in TIMING_KEYS}
    if isinstance(value, list):
        return [strip_timings(v) for v in value]
    return value


def make_golden(directory: Path) -> GoldenSet:
    # Questions use fixture-corpus tokens, so BM25 returns hits (else the hybrid comparison is
    # vacuous). Numbers shared by two docs ("0001" in alpha and zulu) create BM25 score ties.
    words = ("alpha", "beta", "gamma", "delta", "zulu", "yank")
    rows = [
        question(f"fa-{i:03d}", f"how does {words[i % 6]} {(i % 4) + 1:04d} work?")
        for i in range(1, 16)
    ]
    rows += [question(f"fa-9{i:02d}", f"swallow speed {i}?", "unanswerable") for i in range(3)]
    return load_golden(write_golden(directory, rows))


async def stored_traces(pool: Pool, run_id: UUID) -> dict[str, dict[str, Any]]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT i.question_id, t.build_id, t.config_hash, t.query, t.rewritten_query,"
            " t.schema_version, t.det_hash, t.stages"
            " FROM run_items i JOIN traces t ON t.id = i.trace_id"
            " WHERE i.run_id = %s AND i.status = 'done' ORDER BY i.question_id",
            (run_id,),
        )
        return {
            r[0]: {
                "build_id": str(r[1]),
                "config_hash": r[2],
                "query": r[3],
                "rewritten_query": r[4],
                "schema_version": r[5],
                "det_hash": r[6],
                "stages": strip_timings(r[7]),
            }
            for r in await cur.fetchall()
        }


async def gate(
    pool: Pool, golden: GoldenSet, config: dict[str, Any], embedder_factory: Callable[[], Embedder]
) -> None:
    world = await make_world(pool, embedder=embedder_factory())
    n_questions = len(golden.split(Split.DEV))
    assert n_questions > 2 * KILL_AFTER  # the kill must leave work for the resume

    async def start() -> UUID:
        return await runs.start_run(
            pool,
            build_id=world.build_id,
            config_body=config,
            golden=golden,
            split=Split.DEV,
            git_commit=COMMIT,
        )

    async def execute(run_id: UUID, embedder: Embedder) -> runs.RunOutcome:
        return await runs.execute_run(
            pool,
            run_id=run_id,
            config_body=config,
            golden=golden,
            embedder=embedder,
            git_commit=COMMIT,
        )

    fresh_id = await start()
    out = await execute(fresh_id, embedder_factory())
    assert (out.status, out.done) == ("completed", n_questions)

    resumed_id = await start()
    with pytest.raises(Crash):
        await execute(resumed_id, CrashingEmbedder(embedder_factory(), crash_on=KILL_AFTER + 1))
    assert len(await stored_traces(pool, resumed_id)) == KILL_AFTER
    out = await execute(resumed_id, embedder_factory())
    assert (out.status, out.done) == ("completed", n_questions - KILL_AFTER)

    fresh = await stored_traces(pool, fresh_id)
    resumed = await stored_traces(pool, resumed_id)
    assert len(fresh) == n_questions
    # not vacuous: every trace ranks hits (and the hybrid config ran both retrievers + fusion)
    for qid, t in fresh.items():
        assert t["stages"]["vector"]["hits"] and t["stages"]["context"]["chunks"]
        # Unanswerable questions share no token with the corpus: BM25 rightly returns nothing.
        if config.get("retriever") == "hybrid" and not qid.startswith("fa-9"):
            assert t["stages"]["bm25"]["hits"] and t["stages"]["fused"]["hits"]
    assert fresh == resumed  # exact: ranks, scores, context, det_hash


@pytest.mark.integration
@pytest.mark.parametrize("config_name", sorted(CONFIGS))
def test_fresh_and_resumed_runs_store_identical_traces(
    migrated_db_url: str, tmp_path: Path, config_name: str
) -> None:
    golden = make_golden(tmp_path)

    async def scenario(pool: Pool) -> None:
        await gate(pool, golden, CONFIGS[config_name], FakeEmbedder)

    run_async(migrated_db_url, scenario)


@pytest.mark.integration
@pytest.mark.model
@pytest.mark.parametrize("config_name", sorted(CONFIGS))
def test_fresh_and_resumed_runs_store_identical_traces_with_real_e5(
    migrated_db_url: str, tmp_path: Path, config_name: str
) -> None:
    from evidencerag.adapters.embedders.e5 import E5Embedder

    golden = make_golden(tmp_path)

    async def scenario(pool: Pool) -> None:
        # One instance: loads the model once; the embeddings cache is deliberately bypassed
        # for runs (execute_run gets the bare embedder), so queries are really re-embedded.
        shared = E5Embedder()
        await gate(pool, golden, CONFIGS[config_name], lambda: shared)

    run_async(migrated_db_url, scenario)
