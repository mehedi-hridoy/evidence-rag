"""Variance mode (EVAL-14, #140): N answer runs over one seeded sample, one cache namespace each.

Repeat ``i`` runs under ``<provider namespace>|variance:<tag>:<i>``, so repeats are independent
samples and re-executing the same tag replays every call from the cache. The call budget is
shared: each repeat gets what the earlier repeats left. Written by an agent under the
2026-12-12 core-logic waiver (run executor orchestration).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from evidencerag.adapters.golden import GoldenSet
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.embedding import Embedder
from evidencerag.core.evaluation.split import Split
from evidencerag.core.evaluation.variance import (
    VarianceStat,
    repeat_namespace_suffix,
    sample_ids,
    variance_summary,
)
from evidencerag.domain.retrieval import Reranker
from evidencerag.domain.verification import Verifier
from evidencerag.services import metrics, runs
from evidencerag.services.engine import EngineDeps
from evidencerag.services.errors import InvalidPipelineConfig

# repeat namespace suffix -> engine deps (LLM cached under that namespace) and its verifier
RepeatSetup = Callable[[str], tuple[EngineDeps, Verifier | None]]


@dataclass(frozen=True, slots=True, kw_only=True)
class VarianceOutcome:
    run_ids: tuple[UUID, ...]
    statuses: tuple[str, ...]
    fresh_calls: tuple[int, ...]  # uncached LLM calls per repeat
    question_ids: tuple[str, ...]
    summary: dict[str, VarianceStat]


async def _fresh_calls(pool: Pool, run_id: UUID) -> int:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM llm_calls lc JOIN run_items ri ON ri.trace_id = lc.trace_id"
            " WHERE ri.run_id = %s AND NOT lc.cache_hit",
            (run_id,),
        )
        row = await cur.fetchone()
    return int(row[0]) if row else 0


async def _run_means(pool: Pool, run_id: UUID) -> dict[str, float]:
    """Mean of every metric over the run's done items (``metric`` or ``metric:<params>``)."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT mv.metric, mv.params_hash, avg(mv.value) FROM run_items ri"
            " JOIN metric_values mv ON mv.trace_id = ri.trace_id"
            " WHERE ri.run_id = %s AND ri.status = 'done' AND mv.value IS NOT NULL"
            " GROUP BY 1, 2",
            (run_id,),
        )
        rows = await cur.fetchall()
    return {(m if not ph else f"{m}:{ph[:8]}"): float(v) for m, ph, v in rows}


async def run_variance(
    pool: Pool,
    *,
    repeats: int,
    sample: int,
    seed: int,
    tag: str,
    build_id: UUID,
    config_body: dict[str, Any],
    config_name: str,
    golden: GoldenSet,
    split: Split,
    git_commit: str,
    embedder: Embedder,
    setup: RepeatSetup,
    reranker: Reranker | None = None,
    max_llm_calls: int = runs.DEFAULT_MAX_LLM_CALLS,
    verify_timeout_s: float | None = None,
    retry_failed: bool = False,
) -> VarianceOutcome:
    """Start and execute ``repeats`` answer runs over the same sample of ``sample`` questions."""
    if repeats < 1:
        raise InvalidPipelineConfig("--repeats must be >= 1")
    if not tag or "|" in tag or ":" in tag:
        raise InvalidPipelineConfig("--tag must be non-empty and contain no '|' or ':'")
    pool_ids = [q.id for q in golden.split(split)]
    chosen = sample_ids(pool_ids, sample, seed)
    remaining = max_llm_calls
    run_ids: list[UUID] = []
    statuses: list[str] = []
    fresh: list[int] = []
    per_repeat: list[dict[str, float]] = []
    for i in range(repeats):
        deps, verifier = setup(repeat_namespace_suffix(tag, i))
        run_id = await runs.start_run(
            pool,
            build_id=build_id,
            config_body=config_body,
            golden=golden,
            split=split,
            git_commit=git_commit,
            config_name=config_name,
            environment={"variance": {"tag": tag, "repeat": i, "seed": seed, "sample": sample}},
            mode="answer",
            verifier=verifier,
            llm=deps.llm,
            max_llm_calls=remaining,
            question_ids=chosen,
        )
        out = await runs.execute_run(
            pool,
            run_id=run_id,
            config_body=config_body,
            golden=golden,
            embedder=embedder,
            git_commit=git_commit,
            retry_failed=retry_failed,
            reranker=reranker,
            mode="answer",
            engine=deps,
            verifier=verifier,
            max_llm_calls=remaining,
            verify_timeout_s=verify_timeout_s,
        )
        n_fresh = await _fresh_calls(pool, run_id)
        remaining = max(0, remaining - n_fresh)
        run_ids.append(run_id)
        statuses.append(out.status)
        fresh.append(n_fresh)
        await metrics.compute_run_metrics(pool, run_id=run_id, golden=golden)
        per_repeat.append(await _run_means(pool, run_id))
    return VarianceOutcome(
        run_ids=tuple(run_ids),
        statuses=tuple(statuses),
        fresh_calls=tuple(fresh),
        question_ids=tuple(chosen),
        summary=variance_summary(per_repeat),
    )
