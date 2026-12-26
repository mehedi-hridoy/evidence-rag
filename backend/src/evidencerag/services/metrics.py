"""Retrieval metrics computed from stored traces only (WB-2, ADR-010, ADR-0028 §7).

Inputs are the trace's ranked hits, the chunk coordinates of the (immutable) build, and the
golden evidence resolved against the build's documents. Nothing is re-retrieved.

Values are keyed by (trace, metric, metric_version, params_hash) and written with
``ON CONFLICT DO NOTHING``, so computing twice changes nothing. ``params`` holds everything
the metric reads besides the trace (budget or k, theta, golden dataset and version), so a new
golden version or metric version adds rows next to the old ones. ``NULL`` = not applicable
(gold-based metrics on unanswerable questions).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.golden import GoldenSet
from evidencerag.adapters.storage import build_content
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.core.evaluation.resolve import AmbiguousEvidence, EvidenceNotFound, resolve
from evidencerag.domain.evidence import EvidenceSpan
from evidencerag.domain.ids import QuestionId, RunId, TraceId
from evidencerag.domain.question import Question
from evidencerag.domain.trace import Trace
from evidencerag.services.errors import (
    GoldenEvidenceError,
    RunMismatch,
    RunNotFound,
    ServiceError,
)

BUDGETS = (500, 1000, 2000, 4000)  # EVAL-6
THETAS = (0.3, 0.5, 0.7)  # EVAL-5
MRR_K = rm.DEFAULT_MRR_K

Conn = AsyncConnection[TupleRow]
Spans = Sequence[EvidenceSpan]
Chunks = Sequence[rm.RetrievedChunk]


@dataclass(frozen=True, slots=True)
class MetricSpec:
    name: str
    params: dict[str, Any]  # without the dataset keys; added when ``needs_gold``
    needs_gold: bool

    def evaluate(self, spans: Spans, chunks: Chunks) -> float:
        p = self.params
        if self.name == "budget_fill":
            return rm.budget_fill(chunks, p["budget"])
        if self.name == "recall_at_budget":
            return rm.recall_at_budget(spans, chunks, p["budget"], p["theta"])
        if self.name == "hit_at_budget":
            return rm.hit_at_budget(spans, chunks, p["budget"], p["theta"])
        if self.name == "mrr_at_k":
            return rm.mrr_at_k(spans, chunks, p["k"], p["theta"])
        raise ValueError(f"unknown metric {self.name}")


def metric_specs() -> list[MetricSpec]:
    specs: list[MetricSpec] = []
    for budget in BUDGETS:
        specs.append(MetricSpec("budget_fill", {"budget": budget}, False))
        for theta in THETAS:
            p = {"budget": budget, "theta": theta}
            specs.append(MetricSpec("recall_at_budget", p, True))
            specs.append(MetricSpec("hit_at_budget", p, True))
    for theta in THETAS:
        specs.append(MetricSpec("mrr_at_k", {"k": MRR_K, "theta": theta}, True))
    return specs


@dataclass(frozen=True, slots=True, kw_only=True)
class MetricsOutcome:
    run_id: RunId
    traces: int  # traces scored
    skipped: int  # traces without a ranking stage
    written: int  # new metric rows
    existing: int  # rows that were already there


def resolve_gold(
    questions: Iterable[Question], documents: Sequence[build_content.BuildDocument]
) -> dict[QuestionId, list[EvidenceSpan]]:
    """Gold spans of the answerable questions, resolved against the build's documents.

    Loud on any quote that cannot be resolved or whose document is missing or ambiguous (EVAL-1).
    """
    by_name: dict[str, list[build_content.BuildDocument]] = {}
    for d in documents:
        by_name.setdefault(d.filename, []).append(d)
    gold: dict[QuestionId, list[EvidenceSpan]] = {}
    for q in questions:
        if not q.answerable:
            continue
        spans: list[EvidenceSpan] = []
        for quote in q.evidence:
            docs = by_name.get(quote.doc, [])
            if len(docs) != 1:
                raise GoldenEvidenceError(
                    f"question {q.id}: document {quote.doc!r} matches {len(docs)} build documents"
                )
            try:
                spans.append(resolve(quote, docs[0].text, document_id=docs[0].id, question_id=q.id))
            except (EvidenceNotFound, AmbiguousEvidence, ValueError) as exc:
                raise GoldenEvidenceError(str(exc)) from exc
        gold[q.id] = spans
    return gold


async def compute_run_metrics(pool: Pool, *, run_id: UUID, golden: GoldenSet) -> MetricsOutcome:
    """Compute every missing metric value for the finished items of a run. Idempotent.

    Each trace's values commit on their own, so an interruption keeps the finished traces.
    """
    async with pool.connection() as conn:
        await conn.set_autocommit(True)
        try:
            return await _compute(conn, run_id, golden)
        finally:
            try:
                await conn.set_autocommit(False)
            except BaseException:
                await conn.close()


async def _compute(conn: Conn, run_id: UUID, golden: GoldenSet) -> MetricsOutcome:
    run = await repo.get_run(conn, run_id)
    if run is None:
        raise RunNotFound(f"Run {run_id} not found")
    if (golden.dataset, golden.version) != (run.dataset, run.dataset_version):
        raise RunMismatch(
            f"Run {run_id} used golden {run.dataset}/{run.dataset_version}, "
            f"got {golden.dataset}/{golden.version}"
        )
    stored_sha = run.environment.get("golden_sha256")
    if golden.sha256 and stored_sha and golden.sha256 != stored_sha:
        raise RunMismatch(f"Run {run_id} used a different golden file than the one given")
    items = await repo.done_items(conn, run.id)
    by_id = {q.id: q for q in golden.questions}
    missing = [q for q, _ in items if QuestionId(q) not in by_id]
    if missing:
        raise RunMismatch(f"Golden set has no question(s) {missing[:5]} of run {run_id}")
    documents = await build_content.build_documents(conn, run.build_id)
    gold = resolve_gold((by_id[QuestionId(q)] for q, _ in items), documents)
    specs = metric_specs()
    dataset = {"dataset": run.dataset, "dataset_version": run.dataset_version}

    scored = skipped = written = existing = 0
    for question_id, trace_id in items:
        trace = await repo.get_trace(conn, trace_id)
        if run.mode == "answer" and trace is not None:
            new_a, old_a = await _put_answer_values(conn, trace_id, trace)
            written += new_a
            existing += old_a
        final = None if trace is None else trace.ranked_hits()
        if final is None:
            skipped += 1
            continue
        ranked = sorted(final, key=lambda h: h.rank)
        coords = await build_content.chunk_spans(conn, [h.chunk for h in ranked])
        chunks = [
            rm.RetrievedChunk(
                document_id=coords[h.chunk].document_id,
                start=coords[h.chunk].start,
                end=coords[h.chunk].end,
                token_count=coords[h.chunk].token_count,
            )
            for h in ranked
        ]
        spans = gold.get(QuestionId(question_id), [])
        async with conn.transaction():
            for spec in specs:
                value = spec.evaluate(spans, chunks) if (spans or not spec.needs_gold) else None
                params = {**spec.params, **dataset} if spec.needs_gold else spec.params
                new = await repo.put_metric_value(
                    conn,
                    trace_id=trace_id,
                    metric=spec.name,
                    metric_version=rm.METRIC_VERSION,
                    params=params,
                    value=value,
                )
                written += new
                existing += not new
        scored += 1
    return MetricsOutcome(
        run_id=run.id, traces=scored, skipped=skipped, written=written, existing=existing
    )


async def _put_answer_values(conn: Conn, trace_id: UUID, trace: Trace) -> tuple[int, int]:
    """Answer metrics of one trace under ``ANSWER_METRIC_VERSION`` (params ``{}``): ``(new, old)``.

    A trace without a stored answer text (not an answer-run trace) gets nothing.
    """
    if trace.generate is None or trace.generate.text is None:
        return 0, 0
    verify = trace.verify
    verdicts = (
        None
        if verify is None or verify.verdicts is None
        else [{"verdict": v.verdict} for v in verify.verdicts]
    )
    values = am.trace_answer_values(
        text=trace.generate.text,
        n_context=0 if trace.context is None else len(trace.context.chunks),
        verify_present=verify is not None,
        verify_error=None if verify is None else verify.error,
        verdicts=verdicts,
    )
    new = 0
    async with conn.transaction():
        for name in am.ANSWER_METRICS:
            new += await repo.put_metric_value(
                conn,
                trace_id=TraceId(trace_id),
                metric=name,
                metric_version=am.ANSWER_METRIC_VERSION,
                params={},
                value=values[name],
            )
    return new, len(am.ANSWER_METRICS) - new


class BackfillFailed(ServiceError):
    """Some runs failed during a backfill; the others were processed. See ``failures``."""

    code = "backfill_failed"

    def __init__(
        self, failures: dict[RunId, str], outcomes: list[MetricsOutcome], unmatched: list[RunId]
    ) -> None:
        super().__init__(
            f"{len(failures)} run(s) failed: "
            + "; ".join(f"{rid}: {msg}" for rid, msg in failures.items())
        )
        self.failures = failures
        self.outcomes = outcomes
        self.unmatched = unmatched


async def backfill_metrics(
    pool: Pool, *, golden_sets: Sequence[GoldenSet], run_ids: Sequence[UUID] | None = None
) -> tuple[list[MetricsOutcome], list[RunId]]:
    """Fill in missing values for all runs (or ``run_ids``) after a metric or golden bump.

    Unknown run ids raise ``RunNotFound`` before any work. A failing run does not stop the
    others: after all runs were tried, ``BackfillFailed`` carries the failures and the results.
    Returns the outcomes and the runs skipped because no given golden set matches them.
    """
    async with pool.connection() as conn:
        ids = [RunId(r) for r in run_ids] if run_ids is not None else await repo.list_run_ids(conn)
        runs = [(i, await repo.get_run(conn, i)) for i in ids]
    for rid, run in runs:
        if run is None:
            raise RunNotFound(f"Run {rid} not found")
    by_key = {(g.dataset, g.version): g for g in golden_sets}
    outcomes: list[MetricsOutcome] = []
    unmatched: list[RunId] = []
    failures: dict[RunId, str] = {}
    for rid, run in runs:
        assert run is not None
        golden = by_key.get((run.dataset, run.dataset_version))
        if golden is None:
            unmatched.append(rid)
            continue
        try:
            outcomes.append(await compute_run_metrics(pool, run_id=rid, golden=golden))
        except ServiceError as exc:
            failures[rid] = exc.message
    if failures:
        raise BackfillFailed(failures, outcomes, unmatched)
    return outcomes, unmatched
