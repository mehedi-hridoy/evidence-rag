"""Variance mode (EVAL-14, #140): N answer runs over one seeded sample, one cache namespace each.

Repeat ``i`` runs under ``<provider namespace>|variance:<tag>:<i>``, so repeats are independent
samples and re-executing the same tag replays every call from the cache. The call budget is
shared: one ``CallBudget`` runs through every repeat, and the whole job is checked against the
cap before repeat 0 (worst case ``repeats x sample x calls-per-item``). The loop stops at the
first repeat that does not complete; that repeat is reported in ``incomplete_run_id`` and left out
of the summary, since its means cover only some of the sample. Re-running the same tag is the
resume path: it creates new runs and the calls replay from the cache. Written by an agent under
the 2026-12-12 core-logic waiver (run executor orchestration).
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
from evidencerag.services.call_budget import DEFAULT_MAX_LLM_CALLS, CallBudget
from evidencerag.services.engine import EngineDeps
from evidencerag.services.errors import CostCapExceeded, InvalidPipelineConfig

# repeat namespace suffix -> engine deps (LLM cached under that namespace) and its verifier
RepeatSetup = Callable[[str], tuple[EngineDeps, Verifier | None]]


@dataclass(frozen=True, slots=True, kw_only=True)
class VarianceOutcome:
    run_ids: tuple[UUID, ...]
    statuses: tuple[str, ...]
    fresh_calls: tuple[int, ...]  # uncached LLM calls per repeat
    question_ids: tuple[str, ...]
    summary: dict[str, VarianceStat]  # completed repeats only
    incomplete_run_id: UUID | None = None


async def _run_means(pool: Pool, run_id: UUID) -> dict[str, float]:
    """Mean of every metric over the run's done items (``metric`` or ``metric:<params>``)."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            # ORDER BY: float sums depend on row order, and equal repeats must give sd == 0.
            "SELECT mv.metric, mv.params_hash, avg(mv.value ORDER BY mv.value) FROM run_items ri"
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
    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS,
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
    worst = repeats * len(chosen) * runs.calls_per_item(config_body)
    if worst > max_llm_calls:
        raise CostCapExceeded(
            f"variance job: up to {worst} uncached LLM calls ({repeats} repeats x"
            f" {len(chosen)} questions x {runs.calls_per_item(config_body)}) exceed the cap of"
            f" {max_llm_calls}"
        )
    budget = CallBudget(max_llm_calls)
    run_ids: list[UUID] = []
    statuses: list[str] = []
    fresh: list[int] = []
    per_repeat: list[dict[str, float]] = []
    incomplete: UUID | None = None
    for i in range(repeats):
        used_before = budget.used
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
            multilingual_verifier=deps.multilingual_verifier,
            llm=deps.llm,
            max_llm_calls=max_llm_calls,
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
            max_llm_calls=max_llm_calls,
            verify_timeout_s=verify_timeout_s,
            budget=budget,
        )
        n_fresh = budget.used - used_before
        run_ids.append(run_id)
        statuses.append(out.status)
        fresh.append(n_fresh)
        await metrics.compute_run_metrics(pool, run_id=run_id, golden=golden)
        if out.status != "completed":
            incomplete = run_id
            break
        per_repeat.append(await _run_means(pool, run_id))
    return VarianceOutcome(
        run_ids=tuple(run_ids),
        statuses=tuple(statuses),
        fresh_calls=tuple(fresh),
        question_ids=tuple(chosen),
        summary=variance_summary(per_repeat),
        incomplete_run_id=incomplete,
    )
