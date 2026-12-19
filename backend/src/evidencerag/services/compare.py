"""Run comparison (ADR-0036): paired bootstrap on the chosen metric, exact McNemar on Hit@B.

A pure function of stored metric values; computed on request, never stored.
"""

from typing import Any
from uuid import UUID

import numpy as np

from evidencerag.adapters.storage import runs_read as read
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.core.evaluation import stats
from evidencerag.services.answer_report import ANSWER_METRIC_KEYS
from evidencerag.services.errors import NothingToCompare, RunNotFound, RunsNotComparable
from evidencerag.services.run_reports import (
    MetricRef,
    metric_ref,
    run_ref,
    validate_budget_theta,
)


async def compare_runs(
    pool: Pool, run_a: UUID, run_b: UUID, *, metric: str, budget: int, theta: float
) -> dict[str, Any]:
    validate_budget_theta(budget, theta)
    async with pool.connection() as conn:
        rows = []
        for rid in (run_a, run_b):
            row = await read.get_run_row(conn, rid)
            if row is None:
                raise RunNotFound(f"Run {rid} not found")
            rows.append(row)
        ra, rb = rows
        if run_a == run_b:
            raise NothingToCompare("Cannot compare a run with itself")
        if (ra.dataset, ra.dataset_version, ra.split) != (rb.dataset, rb.dataset_version, rb.split):
            raise RunsNotComparable(
                f"Runs differ in dataset, version or split: "
                f"{ra.dataset}/{ra.dataset_version}/{ra.split} vs "
                f"{rb.dataset}/{rb.dataset_version}/{rb.split}"
            )
        ds = {"dataset": ra.dataset, "dataset_version": ra.dataset_version}
        if metric in am.ANSWER_METRICS:
            # Answer metrics exist only for answer runs, under their own metric version.
            if ra.mode != "answer" or rb.mode != "answer":
                raise RunsNotComparable(
                    f"{metric} is an answer metric; both runs must be answer runs "
                    f"(got {ra.mode} and {rb.mode})"
                )
            main = MetricRef(metric, {}, ANSWER_METRIC_KEYS[metric])
            hit = main  # McNemar on "value > 0" of the compared metric
            version = am.ANSWER_METRIC_VERSION
        else:
            main = metric_ref(metric, budget=budget, theta=theta, **ds)
            hit = metric_ref("hit_at_budget", budget=budget, theta=theta, **ds)
            version = rm.METRIC_VERSION
        keys = list({main.key, hit.key})
        items_a = await read.done_item_values(conn, run_a, keys, metric_version=version)
        items_b = await read.done_item_values(conn, run_b, keys, metric_version=version)

    valid_a = {q for q, i in items_a.items() if i.values[main.key] is not None}
    valid_b = {q for q, i in items_b.items() if i.values[main.key] is not None}
    paired = sorted(valid_a & valid_b)
    if not paired:
        raise NothingToCompare("No question has a value for this metric in both runs")
    va = [float(items_a[q].values[main.key] or 0.0) for q in paired]
    vb = [float(items_b[q].values[main.key] or 0.0) for q in paired]

    interval = stats.paired_bootstrap(va, vb)
    wins, losses, ties = stats.wins_losses_ties(va, vb)

    hit_ids = [
        q
        for q in paired
        if items_a[q].values[hit.key] is not None and items_b[q].values[hit.key] is not None
    ]
    hit_a = [(items_a[q].values[hit.key] or 0.0) > 0 for q in hit_ids]
    hit_b = [(items_b[q].values[hit.key] or 0.0) > 0 for q in hit_ids]
    mc = stats.mcnemar_exact(hit_a, hit_b)

    def hit_of(items: dict[str, read.DoneItem], q: str) -> bool | None:
        v = items[q].values[hit.key]
        return None if v is None else v > 0

    questions = [
        {
            "question_id": q,
            "question_type": items_a[q].question_type
            or items_b[q].question_type
            or read.UNKNOWN_TYPE,
            "value_a": x,
            "value_b": y,
            "diff": y - x,
            "hit_a": hit_of(items_a, q),
            "hit_b": hit_of(items_b, q),
            "trace_a": items_a[q].trace_id,
            "trace_b": items_b[q].trace_id,
        }
        for q, x, y in zip(paired, va, vb, strict=True)
    ]
    questions.sort(key=lambda r: (r["diff"], r["question_id"]))
    n = len(paired)
    return {
        "a": run_ref(ra),
        "b": run_ref(rb),
        "metric": {"name": metric, "params": main.params},
        "n": n,
        "mean_a": float(np.mean(va)),
        "mean_b": float(np.mean(vb)),
        "mean_diff": interval.mean_diff,
        "interval": {
            "low": interval.low,
            "high": interval.high,
            "confidence": interval.confidence,
            "resamples": interval.resamples,
            "seed": interval.seed,
        },
        "verdict": stats.verdict(interval),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "mcnemar": {
            "metric": hit.name,
            "n": len(hit_ids),
            "a_only": mc.a_only,
            "b_only": mc.b_only,
            "p_value": mc.p_value,
        },
        "excluded": {"missing_a": len(valid_b - valid_a), "missing_b": len(valid_a - valid_b)},
        "stats_version": stats.STATS_VERSION,
        "questions": questions,
    }
