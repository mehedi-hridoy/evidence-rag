"""The results dashboard: newest run per setup and test set (ADR-0057). Reads stored values only."""

from dataclasses import asdict
from typing import Any
from uuid import UUID

from evidencerag.adapters.storage import runs_read as read
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.core.evaluation.overview import GradedAnswer, count_answers
from evidencerag.core.judges import CORRECTNESS_METRIC, CORRECTNESS_RUBRIC_VERSION
from evidencerag.services.answer_report import ANSWER_PARAMS_HASH
from evidencerag.services.compare import compare_runs
from evidencerag.services.errors import NothingToCompare, RunsNotComparable
from evidencerag.services.judges import JUDGE_METRIC_VERSION
from evidencerag.services.run_reports import DEFAULT_THETA, metric_ref, validate_budget_theta

MAX_RUNS = 1000  # newest runs considered
METRIC = "recall_at_budget"

SetupKey = tuple[str, bool, str]  # retriever, reranked, chunker name
TestSet = tuple[str, str, str]  # dataset, version, split
BASELINE: SetupKey = ("vector", False, "fixed")


def _setup_key(row: read.RunRow, chunkers: dict[UUID, dict[str, Any]]) -> SetupKey:
    body = row.config_body or {}
    rerank = body.get("rerank")
    return (
        str(body.get("retriever", "vector")),
        isinstance(rerank, dict) and bool(rerank.get("enabled")),
        str(chunkers.get(row.build_id, {}).get("name", "unknown")),
    )


async def _versus(pool: Pool, base: UUID, run: UUID, budget: int) -> dict[str, Any] | None:
    """The run against plain vector search; None when the two cannot be compared."""
    try:
        c = await compare_runs(pool, base, run, metric=METRIC, budget=budget, theta=DEFAULT_THETA)
    except (NothingToCompare, RunsNotComparable):
        return None
    return {
        "baseline_run_id": base,
        "verdict": {"b_better": "better", "a_better": "worse"}.get(c["verdict"], "unclear"),
        "mean_diff": c["mean_diff"],
        "low": c["interval"]["low"],
        "high": c["interval"]["high"],
        "n": c["n"],
    }


async def _answers(conn: read.Conn, row: read.RunRow) -> dict[str, Any]:
    rows = await read.graded_rows(
        conn,
        row.id,
        answer_version=am.ANSWER_METRIC_VERSION,
        answer_params_hash=ANSWER_PARAMS_HASH,
        judge_metric=CORRECTNESS_METRIC,
        judge_version=JUDGE_METRIC_VERSION,
        rubric_version=CORRECTNESS_RUBRIC_VERSION,
    )
    counts = count_answers([GradedAnswer(r.answerable, r.abstained, r.grades) for r in rows])
    times = await read.median_step_times(conn, row.id)
    return {
        "run_id": row.id,
        "model": (row.config_body or {}).get("model"),
        "counts": None if counts is None else asdict(counts),
        "times": asdict(times) if times.n else None,
    }


async def evaluation_summary(pool: Pool, *, budget: int) -> dict[str, Any]:
    validate_budget_theta(budget, DEFAULT_THETA)
    async with pool.connection() as conn:
        rows = [
            r
            for r in await read.list_run_rows(conn, after=None, limit=MAX_RUNS)
            if r.status == "completed" and not r.environment.get("variance")
        ]
        chunkers = await read.build_chunkers(conn, list({r.build_id for r in rows}))
        refs = {
            r.id: metric_ref(
                METRIC,
                budget=budget,
                theta=DEFAULT_THETA,
                dataset=r.dataset,
                dataset_version=r.dataset_version,
            )
            for r in rows
            if r.mode != "answer"
        }
        aggs = await read.metric_aggregates(
            conn,
            [(rid, *ref.key) for rid, ref in refs.items()],
            metric_version=rm.METRIC_VERSION,
        )
        means = {rid: aggs.get((rid, None, *ref.key)) for rid, ref in refs.items()}
        retrieval: dict[TestSet, dict[SetupKey, tuple[read.RunRow, float, int]]] = {}
        answers: dict[TestSet, dict[str, Any]] = {}
        for r in rows:  # newest first: the first one of each kind that has its numbers wins
            test_set = (r.dataset, r.dataset_version, r.split)
            if r.mode == "answer":
                if test_set not in answers or answers[test_set]["counts"] is None:
                    found = await _answers(conn, r)
                    if test_set not in answers or found["counts"] is not None:
                        answers[test_set] = found
            elif (agg := means[r.id]) is not None and agg.mean is not None:
                retrieval.setdefault(test_set, {}).setdefault(
                    _setup_key(r, chunkers), (r, agg.mean, agg.n)
                )

    test_sets = []
    for ts in sorted({*retrieval, *answers}):
        setups: list[dict[str, Any]] = []
        base = retrieval.get(ts, {}).get(BASELINE)
        for key, (r, mean, n) in retrieval.get(ts, {}).items():
            setups.append(
                {
                    "run_id": r.id,
                    "created_at": r.created_at,
                    "retriever": key[0],
                    "reranked": key[1],
                    "chunker": key[2],
                    "baseline": key == BASELINE,
                    "mean": mean,
                    "n": n,
                    "versus": None
                    if base is None or key == BASELINE
                    else await _versus(pool, base[0].id, r.id, budget),
                }
            )
        setups.sort(key=lambda s: (-s["mean"], s["retriever"], s["reranked"], s["chunker"]))
        test_sets.append(
            {
                "dataset": ts[0],
                "dataset_version": ts[1],
                "split": ts[2],
                "setups": setups,
                "answers": answers.get(ts),
            }
        )
    return {"budget": budget, "theta": DEFAULT_THETA, "test_sets": test_sets}
