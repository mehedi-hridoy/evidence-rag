"""Workbench read side for runs and pipeline configs (ADR-0036). The browser computes nothing."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from evidencerag.adapters.storage import pipeline_configs as configs_repo
from evidencerag.adapters.storage import runs_read as read
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import QuestionId
from evidencerag.domain.pipeline import normalized_config_hash
from evidencerag.domain.question import Question
from evidencerag.services.answer_report import answer_block
from evidencerag.services.errors import InvalidInput, InvalidPipelineConfig, RunNotFound
from evidencerag.services.metrics import BUDGETS, MRR_K, THETAS

DEFAULT_BUDGET = 2000
DEFAULT_THETA = 0.5
HEADLINE = ("recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill")
GOLD_METRICS = frozenset({"recall_at_budget", "hit_at_budget", "mrr_at_k"})


def split_by_language_register(
    questions: Iterable[Question], values: Mapping[QuestionId, float | None]
) -> dict[str, list[dict[str, Any]]] | None:
    """Mean of one per-question metric by query language and by register, each with n.

    Keyed only when the golden file has the fields: returns None when no question has a
    ``language`` or ``register`` (v1 files), and a question without the field is left out of
    that split. ``n_questions`` counts the questions in the group, ``n`` those with a value
    (None values, e.g. no gold spans, are skipped). Only the QUERY language is split: the
    document language is not stored anywhere yet, so query-lang x doc-lang needs a
    per-document language first. Groups are sorted by key.
    """
    qs = list(questions)
    if not any(q.language or q.register for q in qs):
        return None

    def group(attr: str) -> list[dict[str, Any]]:
        buckets: dict[str, list[float | None]] = {}
        for q in qs:
            key = getattr(q, attr)
            if key is not None:
                buckets.setdefault(key, []).append(values.get(q.id))
        out = []
        for key in sorted(buckets):
            got = [v for v in buckets[key] if v is not None]
            out.append(
                {
                    "key": key,
                    "n_questions": len(buckets[key]),
                    "n": len(got),
                    "mean": sum(got) / len(got) if got else None,
                }
            )
        return out

    return {"by_language": group("language"), "by_register": group("register")}


@dataclass(frozen=True, slots=True)
class MetricRef:
    """One stored metric: its display params and the ``params_hash`` it was written under."""

    name: str
    params: dict[str, Any]
    key: read.MetricKey


def validate_budget_theta(budget: int, theta: float) -> None:
    if budget not in BUDGETS:
        raise InvalidInput(f"budget must be one of {list(BUDGETS)}")
    if theta not in THETAS:
        raise InvalidInput(f"theta must be one of {list(THETAS)}")


def metric_ref(
    name: str, *, budget: int, theta: float, dataset: str, dataset_version: str
) -> MetricRef:
    """Params exactly as ``services/metrics.py`` writes them (dataset keys only if gold)."""
    if name == "budget_fill":
        params: dict[str, Any] = {"budget": budget}
    elif name == "mrr_at_k":
        params = {"k": MRR_K, "theta": theta}
    elif name in ("recall_at_budget", "hit_at_budget"):
        params = {"budget": budget, "theta": theta}
    else:
        raise InvalidInput(f"unknown metric {name!r}; expected one of {list(HEADLINE)}")
    stored = (
        {**params, "dataset": dataset, "dataset_version": dataset_version}
        if name in GOLD_METRICS
        else params
    )
    return MetricRef(name, params, (name, sha256_hex(canonical_json(stored))))


def _metric(
    ref: MetricRef,
    run_id: UUID,
    aggs: dict[tuple[UUID, str | None, str, str], read.Aggregate],
    type_: str | None = None,
) -> dict[str, Any]:
    agg = aggs.get((run_id, type_, *ref.key))
    return {
        "name": ref.name,
        "params": ref.params,
        "mean": None if agg is None else agg.mean,
        "n": 0 if agg is None else agg.n,
    }


def _retriever(body: dict[str, Any] | None) -> str | None:
    return None if body is None else str(body.get("retriever", "vector"))


def _common(row: read.RunRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "mode": row.mode,
        "status": row.status,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
        "collection": {"id": row.collection_id, "name": row.collection_name},
        "build_id": row.build_id,
        "dataset": row.dataset,
        "dataset_version": row.dataset_version,
        "split": row.split,
        "git_commit": row.git_commit,
        "counts": {
            "total": row.total,
            "done": row.done,
            "failed": row.failed,
            "pending": row.pending,
        },
    }


def run_ref(row: read.RunRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "created_at": row.created_at,
        "build_id": row.build_id,
        "config": {
            "hash": row.config_hash,
            "name": row.config_name,
            "retriever": _retriever(row.config_body),
        },
    }


def _headline_refs(row: read.RunRow, budget: int, theta: float) -> list[MetricRef]:
    return [
        metric_ref(
            n,
            budget=budget,
            theta=theta,
            dataset=row.dataset,
            dataset_version=row.dataset_version,
        )
        for n in HEADLINE
    ]


async def list_runs(
    pool: Pool, *, after: tuple[datetime, UUID] | None, limit: int
) -> tuple[list[dict[str, Any]], tuple[datetime, UUID] | None]:
    async with pool.connection() as conn:
        rows = await read.list_run_rows(conn, after=after, limit=limit + 1)
        page = rows[:limit]
        refs = {r.id: _headline_refs(r, DEFAULT_BUDGET, DEFAULT_THETA) for r in page}
        aggs = await read.metric_aggregates(
            conn,
            [(rid, ref.key[0], ref.key[1]) for rid, rs in refs.items() for ref in rs],
            metric_version=rm.METRIC_VERSION,
        )
    items = [
        {
            **_common(r),
            "config": {
                "hash": r.config_hash,
                "name": r.config_name,
                "retriever": _retriever(r.config_body),
            },
            "metrics": [_metric(ref, r.id, aggs) for ref in refs[r.id]],
        }
        for r in page
    ]
    nxt = (page[-1].created_at, page[-1].id) if len(rows) > limit else None
    return items, nxt


async def get_run_detail(pool: Pool, run_id: UUID, *, budget: int, theta: float) -> dict[str, Any]:
    validate_budget_theta(budget, theta)
    async with pool.connection() as conn:
        row = await read.get_run_row(conn, run_id)
        if row is None:
            raise RunNotFound(f"Run {run_id} not found")
        head = _headline_refs(row, budget, theta)
        sens = {
            t: [
                metric_ref(
                    n,
                    budget=budget,
                    theta=t,
                    dataset=row.dataset,
                    dataset_version=row.dataset_version,
                )
                for n in ("recall_at_budget", "hit_at_budget")
            ]
            for t in THETAS
        }
        wanted = [(run_id, *ref.key) for ref in head]
        wanted += [(run_id, *ref.key) for refs in sens.values() for ref in refs]
        version = rm.METRIC_VERSION
        totals = await read.metric_aggregates(conn, wanted, metric_version=version)
        typed = await read.metric_aggregates(
            conn, [(run_id, *ref.key) for ref in head], metric_version=version, by_type=True
        )
        counts = await read.type_counts(conn, run_id)
        answer = await answer_block(conn, row)
    return {
        **_common(row),
        "answer": answer,
        "config": {"hash": row.config_hash, "name": row.config_name, "body": row.config_body},
        "environment": row.environment,
        "metric_version": version,
        "metrics": [_metric(ref, run_id, totals) for ref in head],
        "by_type": [
            {
                "type": t,
                "n_questions": counts[t],
                "metrics": [_metric(ref, run_id, typed, t) for ref in head],
            }
            for t in sorted(counts)
        ],
        "sensitivity": [
            {
                "theta": t,
                "recall_at_budget": _metric(refs[0], run_id, totals),
                "hit_at_budget": _metric(refs[1], run_id, totals),
            }
            for t, refs in sens.items()
        ],
    }


async def list_run_items(
    pool: Pool, run_id: UUID, *, after: str | None, limit: int, budget: int, theta: float
) -> tuple[list[dict[str, Any]], str | None]:
    validate_budget_theta(budget, theta)
    async with pool.connection() as conn:
        row = await read.get_run_row(conn, run_id)
        if row is None:
            raise RunNotFound(f"Run {run_id} not found")
        rows = await read.list_item_rows(conn, run_id, after=after, limit=limit + 1)
        page = rows[:limit]
        refs = _headline_refs(row, budget, theta)
        values = await read.values_for_traces(
            conn,
            [r.trace_id for r in page if r.trace_id is not None],
            [ref.key for ref in refs],
            metric_version=rm.METRIC_VERSION,
        )
    items = [
        {
            "question_id": r.question_id,
            "question_type": r.question_type or read.UNKNOWN_TYPE,
            "answerable": r.answerable,
            "status": r.status,
            "error": r.error,
            "trace_id": r.trace_id,
            "query": r.query,
            "values": {
                ref.name: (None if r.trace_id is None else values.get((r.trace_id, *ref.key)))
                for ref in refs
            },
        }
        for r in page
    ]
    return items, (page[-1].question_id if len(rows) > limit else None)


def _config_out(c: configs_repo.PipelineConfig) -> dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "config_hash": c.config_hash,
        "body": c.body,
        "created_at": c.created_at,
    }


async def list_pipeline_configs(pool: Pool) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return [_config_out(c) for c in await read.list_pipeline_configs(conn, limit=200)]


async def create_pipeline_config(
    pool: Pool, *, name: str, body: dict[str, Any]
) -> tuple[dict[str, Any], bool]:
    """Validate (``InvalidPipelineConfig``) and store; the second return is True if new."""
    try:
        normalized, _ = normalized_config_hash(body)
    except ValueError as exc:
        raise InvalidPipelineConfig(f"config: {exc}") from exc
    async with pool.connection() as conn, conn.transaction():
        cfg = await configs_repo.insert_or_get(conn, name=name, body=normalized)
    return _config_out(cfg), cfg.created
