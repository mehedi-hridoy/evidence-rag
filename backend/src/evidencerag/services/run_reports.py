"""Workbench read side for runs and pipeline configs (ADR-0036). The browser computes nothing."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from evidencerag.adapters.storage import pipeline_configs as configs_repo
from evidencerag.adapters.storage import runs_read as read
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.core.evaluation.strata import Cell, StratumItem, has_strata, stratify
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.pipeline import normalized_config_hash
from evidencerag.domain.question import LANGUAGES, REGISTERS
from evidencerag.services.answer_report import answer_block
from evidencerag.services.errors import InvalidInput, InvalidPipelineConfig, RunNotFound
from evidencerag.services.metrics import BUDGETS, MRR_K, THETAS

DEFAULT_BUDGET = 2000
DEFAULT_THETA = 0.5
HEADLINE = ("recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill")
GOLD_METRICS = frozenset({"recall_at_budget", "hit_at_budget", "mrr_at_k"})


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


def answer_refs(row: read.RunRow) -> list[MetricRef]:
    """Answer-metric refs shown per query language. None exist yet (#124 and the judges add
    them here), so this returns ``[]``."""
    return []


PAIR_GRID = [(q, d) for q in LANGUAGES for d in LANGUAGES]
REGISTER_GRID = [(r,) for r in REGISTERS]
LANGUAGE_GRID = [(q,) for q in LANGUAGES]


def pair_key(i: StratumItem) -> tuple[str, ...] | None:
    """(question language, evidence language); None if either is unknown (e.g. unanswerable)."""
    if i.query_language is None or i.evidence_language is None:
        return None
    return (i.query_language, i.evidence_language)


def register_key(i: StratumItem) -> tuple[str, ...] | None:
    return None if i.register is None else (i.register,)


def language_key(i: StratumItem) -> tuple[str, ...] | None:
    return None if i.query_language is None else (i.query_language,)


def _cell_metrics(cell: Cell, refs: list[MetricRef]) -> list[dict[str, Any]]:
    out = []
    for ref in refs:
        mean, n = cell.stats[ref.key]
        out.append({"name": ref.name, "params": ref.params, "mean": mean, "n": n})
    return out


def build_splits(
    strata: list[read.StrataRow],
    values: dict[tuple[UUID, str, str], float | None],
    head: list[MetricRef],
    answer: list[MetricRef],
) -> dict[str, Any] | None:
    """Language and register splits of one run, or None when no item has strata (ADR-0040 §11).

    The unit is the question; the document language is the language of the gold evidence.
    """
    refs = [*head, *answer]
    keys = [r.key for r in refs]
    items = [
        StratumItem(
            query_language=r.question_language,
            register=r.question_register,
            evidence_language=r.evidence_language,
            values=(
                {k: values.get((r.trace_id, *k)) for k in keys}
                if r.status == "done" and r.trace_id is not None
                else {}
            ),
        )
        for r in strata
    ]
    if not has_strata(items):
        return None

    pairs = stratify(items, pair_key, PAIR_GRID, [r.key for r in head])
    regs = stratify(items, register_key, REGISTER_GRID, [r.key for r in head])
    langs = stratify(items, language_key, LANGUAGE_GRID, keys)
    return {
        "document_language_basis": "evidence",
        "by_language_pair": [
            {
                "query_language": c.key[0],
                "document_language": c.key[1],
                "n_questions": c.n_questions,
                "metrics": _cell_metrics(c, head),
            }
            for c in pairs
        ],
        "by_register": [
            {"register": c.key[0], "n_questions": c.n_questions, "metrics": _cell_metrics(c, head)}
            for c in regs
        ],
        "by_query_language": [
            {"language": c.key[0], "n_questions": c.n_questions, "metrics": _cell_metrics(c, refs)}
            for c in langs
        ],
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
        strata = await read.item_strata(conn, run_id)
        answer = answer_refs(row)
        split_values = await read.values_for_traces(
            conn,
            [r.trace_id for r in strata if r.trace_id is not None and r.status == "done"],
            [ref.key for ref in [*head, *answer]],
            metric_version=version,
        )
        answer_rep = await answer_block(conn, row, strata)
    return {
        **_common(row),
        "answer": answer_rep,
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
        "splits": build_splits(strata, split_values, head, answer),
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
