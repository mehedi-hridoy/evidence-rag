"""Run comparison (ADR-0036): paired bootstrap on the chosen metric, exact McNemar on Hit@B.

A pure function of stored metric values; computed on request, never stored.
"""

from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID

import numpy as np

from evidencerag.adapters.storage import runs_read as read
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.core.evaluation import stats
from evidencerag.core.evaluation.strata import StratumItem, has_strata, ordered_keys
from evidencerag.services.errors import NothingToCompare, RunNotFound, RunsNotComparable
from evidencerag.services.run_reports import (
    LANGUAGE_GRID,
    PAIR_GRID,
    REGISTER_GRID,
    language_key,
    metric_ref,
    pair_key,
    register_key,
    run_ref,
    validate_budget_theta,
)

# A split cell is compared only with at least this many paired questions. Below 10 the
# percentile bootstrap of a mean difference has too few distinct resamples to give a stable
# 95% interval, and the exact McNemar test cannot reach p < 0.05 with fewer than 6 discordant
# questions. Cells under the threshold report their n and the reason, not a verdict.
MIN_CELL_N = 10
SKIP_TOO_FEW = "too_few_questions"


def _cell_comparison(
    ids: list[str],
    va: dict[str, float],
    vb: dict[str, float],
    hits: dict[str, tuple[bool, bool]],
) -> dict[str, Any]:
    """Paired comparison over the questions ``ids`` (all paired on the main metric)."""
    n = len(ids)
    a = [va[q] for q in ids]
    b = [vb[q] for q in ids]
    means: dict[str, Any] = {
        "mean_a": float(np.mean(a)) if n else None,
        "mean_b": float(np.mean(b)) if n else None,
    }
    if n < MIN_CELL_N:
        return {"n": n, "status": "skipped", "reason": SKIP_TOO_FEW, **means, "comparison": None}
    interval = stats.paired_bootstrap(a, b)
    wins, losses, ties = stats.wins_losses_ties(a, b)
    hit_ids = [q for q in ids if q in hits]
    mc = stats.mcnemar_exact([hits[q][0] for q in hit_ids], [hits[q][1] for q in hit_ids])
    return {
        "n": n,
        "status": "ok",
        "reason": None,
        **means,
        "comparison": {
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
                "metric": "hit_at_budget",
                "n": len(hit_ids),
                "a_only": mc.a_only,
                "b_only": mc.b_only,
                "p_value": mc.p_value,
            },
        },
    }


def _labels(r: read.StrataRow) -> tuple[str | None, str | None, str | None]:
    return (r.question_language, r.question_register, r.evidence_language)


def _labels_of(i: StratumItem | None) -> tuple[str | None, str | None, str | None] | None:
    return None if i is None else (i.query_language, i.register, i.evidence_language)


def build_compare_splits(
    strata_a: list[read.StrataRow],
    strata_b: list[read.StrataRow],
    paired: list[str],
    va: dict[str, float],
    vb: dict[str, float],
    hits: dict[str, tuple[bool, bool]],
) -> dict[str, Any] | None:
    """Per language/register cell, the paired comparison of the questions in the cell.

    None unless both runs have strata. Cell membership comes from run A's frozen labels
    (questions are the same in both runs: dataset, version and split must match). The same
    grid and order as the run-detail splits, empty cells included. ``strata_mismatch`` counts
    paired questions whose labels differ between the runs (0 when the golden file is the same).
    Per-cell verdicts are exploratory (ADR-0044).
    """
    items_a = {
        r.question_id: StratumItem(
            query_language=r.question_language,
            register=r.question_register,
            evidence_language=r.evidence_language,
            values={},
        )
        for r in strata_a
    }
    items_b = [
        StratumItem(
            query_language=r.question_language,
            register=r.question_register,
            evidence_language=r.evidence_language,
            values={},
        )
        for r in strata_b
    ]
    if not has_strata(list(items_a.values())) or not has_strata(items_b):
        return None

    def table(
        key: Callable[[StratumItem], tuple[str, ...] | None], grid: Sequence[tuple[str, ...]]
    ) -> list[tuple[tuple[str, ...], dict[str, Any]]]:
        members: dict[tuple[str, ...], list[str]] = {}
        for q in paired:
            k = key(items_a[q]) if q in items_a else None
            if k is not None:
                members.setdefault(k, []).append(q)
        return [
            (k, _cell_comparison(members.get(k, []), va, vb, hits))
            for k in ordered_keys(grid, members)
        ]

    labels_b = {r.question_id: _labels(r) for r in strata_b}
    mismatch = sum(1 for q in paired if _labels_of(items_a.get(q)) != labels_b.get(q))
    return {
        "document_language_basis": "evidence",
        "inference": "exploratory",
        "min_n": MIN_CELL_N,
        "strata_mismatch": mismatch,
        "by_language_pair": [
            {"query_language": k[0], "document_language": k[1], **c}
            for k, c in table(pair_key, PAIR_GRID)
        ],
        "by_register": [{"register": k[0], **c} for k, c in table(register_key, REGISTER_GRID)],
        "by_query_language": [
            {"language": k[0], **c} for k, c in table(language_key, LANGUAGE_GRID)
        ],
    }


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
        # ADR-0043 point 6: golden v1 is pinned by hash; runs on different golden files must
        # never be mixed. Legacy runs with no recorded sha are allowed (same leniency as
        # services/metrics.py, which only checks when both shas exist).
        sha_a = ra.environment.get("golden_sha256")
        sha_b = rb.environment.get("golden_sha256")
        if sha_a and sha_b and sha_a != sha_b:
            raise RunsNotComparable(
                "Runs were made against different golden files (golden_sha256 differs)"
            )
        ds = {"dataset": ra.dataset, "dataset_version": ra.dataset_version}
        main = metric_ref(metric, budget=budget, theta=theta, **ds)
        hit = metric_ref("hit_at_budget", budget=budget, theta=theta, **ds)
        keys = list({main.key, hit.key})
        version = rm.METRIC_VERSION
        items_a = await read.done_item_values(conn, run_a, keys, metric_version=version)
        items_b = await read.done_item_values(conn, run_b, keys, metric_version=version)
        strata_a = await read.item_strata(conn, run_a)
        strata_b = await read.item_strata(conn, run_b)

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

    splits = build_compare_splits(
        strata_a,
        strata_b,
        paired,
        dict(zip(paired, va, strict=True)),
        dict(zip(paired, vb, strict=True)),
        dict(zip(hit_ids, zip(hit_a, hit_b, strict=True), strict=True)),
    )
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
            "metric": "hit_at_budget",
            "n": len(hit_ids),
            "a_only": mc.a_only,
            "b_only": mc.b_only,
            "p_value": mc.p_value,
        },
        "excluded": {"missing_a": len(valid_b - valid_a), "missing_b": len(valid_a - valid_b)},
        "stats_version": stats.STATS_VERSION,
        "splits": splits,
        "questions": questions,
    }
