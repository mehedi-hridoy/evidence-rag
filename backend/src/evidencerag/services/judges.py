"""LLM judges over the traces of a finished answer run (EVAL-7, ADR-0040 §8).

CORE LOGIC (metrics): written by the agent under the 2026-12-12 waiver; the user may take it
over.

A judge is a metric: one value per (trace, metric) in ``metric_values`` with params
``{judge_model, rubric_version}``, so reports and run comparison read it like any other metric.
Values are written with ``ON CONFLICT DO NOTHING`` and a trace/metric that already has a row is
skipped before any call, so running twice makes no new call and changes nothing. Calls go through
the caller's ``CachedLLMClient`` (EVAL-14), so even a rerun after a failure replays the cache.
Judges never run in CI and never inside the run executor.

Reads the trace shape of the answer-run design (docs/design/answer-eval-runs.md §4): the answer is
``stages.generate.text`` and the context ``stages.context.chunks`` (chunk ids). Traces without
answer text (retrieval runs, failed generations) are counted as ``no_answer`` and skipped.

Every call writes an ``llm_calls`` row with stage ``judge`` (ADR-0040 §9); with a verdict it is
in the same transaction as the ``metric_values`` row. A reply that fails the strict parser is
cached like any other, so a rerun replays the same parse error: bypass the cache (EVAL-14) to
ask again.

``max_llm_calls`` is the local copy of the cap pattern of #124: it counts cache misses only and
is checked before every call, so a run never exceeds it; a stopped run resumes by running again.
Five consecutive provider errors stop the run (the same rule as the executor).
"""

import time
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog

from evidencerag.adapters.golden import GoldenSet
from evidencerag.adapters.storage import build_content
from evidencerag.adapters.storage import generations as generations_repo
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core import judges as j
from evidencerag.core.llm import LLMClient, LLMError, Message
from evidencerag.domain.answer import LLM_SEED, is_abstention
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import ChunkId, QuestionId, RunId, TraceId
from evidencerag.domain.question import Question
from evidencerag.services.errors import JudgeRefused, RunMismatch, RunNotFound

log = structlog.get_logger("evidencerag.judges")

JUDGE_METRIC_VERSION = 1
DEFAULT_MAX_LLM_CALLS = 200  # ADR-0040 §6
MAX_CONSECUTIVE_ERRORS = 5
MAX_TOKENS = 64  # a reply is {"label": "..."}
ALL_JUDGES = ("correctness", "faithfulness")
MODELS_LOCK = Path(__file__).resolve().parents[4] / "deploy" / "llm" / "models.lock"


def lock_families(path: Path = MODELS_LOCK) -> dict[str, str]:
    """Model name -> family from ``deploy/llm/models.lock`` (ADR-0040 §9); empty when absent
    (an installed wheel), which leaves the name-based fallback."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return {m["name"]: m["family"] for m in data.get("model", []) if "family" in m}


@dataclass(frozen=True, slots=True, kw_only=True)
class JudgeOutcome:
    run_id: RunId
    judge_model: str
    written: int  # new metric rows (including not-applicable NULL rows)
    existing: int  # judgements that already had a row: no call made
    not_applicable: int  # NULL rows written (unanswerable question, abstention, no context)
    no_answer: int  # traces without stored answer text
    parse_errors: int  # replies that failed the strict parser: nothing written
    llm_errors: int
    calls: int  # cache misses: real model calls
    cache_hits: int
    stopped: str | None  # None | "call_cap" | "llm_errors"


@dataclass(frozen=True, slots=True)
class _Item:
    question_id: str
    trace_id: TraceId
    answer: str | None
    generator: str | None
    chunk_ids: tuple[str, ...]


def _params(judge_model: str, rubric_version: int) -> dict[str, Any]:
    return {"judge_model": judge_model, "rubric_version": rubric_version}


def _answer_of(stages: dict[str, Any]) -> tuple[str | None, str | None]:
    gen = stages.get("generate")
    if not isinstance(gen, dict) or gen.get("finish_reason") in ("error", "cancelled"):
        return None, None
    text = gen.get("text")
    model = gen.get("model")
    return (text if isinstance(text, str) else None), (model if isinstance(model, str) else None)


async def judge_run(
    pool: Pool,
    *,
    run_id: UUID,
    golden: GoldenSet,
    llm: LLMClient,
    judge_model: str,
    which: Sequence[str] = ALL_JUDGES,
    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS,
    provider: str = "openai",
    families: Mapping[str, str] | None = None,
) -> JudgeOutcome:
    """Judge every finished item of an answer run. Idempotent; see the module docstring."""
    unknown = [w for w in which if w not in ALL_JUDGES]
    if unknown:
        raise ValueError(f"unknown judge(s) {unknown}")
    async with pool.connection() as conn:
        run = await repo.get_run(conn, run_id)
        if run is None:
            raise RunNotFound(f"Run {run_id} not found")
        if (golden.dataset, golden.version) != (run.dataset, run.dataset_version):
            raise RunMismatch(
                f"Run {run_id} used golden {run.dataset}/{run.dataset_version}, "
                f"got {golden.dataset}/{golden.version}"
            )
        by_id = {q.id: q for q in golden.questions}
        items: list[_Item] = []
        for qid, tid in await repo.done_items(conn, run.id):
            if QuestionId(qid) not in by_id:
                raise RunMismatch(f"Golden set has no question {qid!r} of run {run_id}")
            stages = await repo.get_trace_stages(conn, tid) or {}
            answer, generator = _answer_of(stages)
            ctx = stages.get("context")
            chunks = ctx.get("chunks", []) if isinstance(ctx, dict) else []
            items.append(
                _Item(
                    question_id=qid,
                    trace_id=tid,
                    answer=answer,
                    generator=generator,
                    chunk_ids=tuple(str(c) for c in chunks),
                )
            )
    answered = [i for i in items if i.answer is not None]
    if not answered:
        raise JudgeRefused(
            f"Run {run_id} has no stored answers (a retrieval run, or traces without"
            " generate.text); judges need an answer run"
        )
    try:
        j.check_judge_family(
            judge_model,
            sorted({i.generator for i in answered if i.generator}),
            lock_families() if families is None else families,
        )
    except j.JudgeFamilyError as exc:
        raise JudgeRefused(str(exc)) from exc

    st = _State(max_llm_calls, provider)
    st.no_answer = len(items) - len(answered)
    for item in answered:
        question = by_id[QuestionId(item.question_id)]
        for name in which:
            if st.stopped:
                break
            if name == "correctness":
                await _judge_correctness(pool, llm, judge_model, item, question, st)
            else:
                await _judge_faithfulness(pool, llm, judge_model, item, st)
        if st.stopped:
            break
    return JudgeOutcome(
        run_id=run.id,
        judge_model=judge_model,
        written=st.written,
        existing=st.existing,
        not_applicable=st.not_applicable,
        no_answer=st.no_answer,
        parse_errors=st.parse_errors,
        llm_errors=st.llm_errors,
        calls=st.calls,
        cache_hits=st.cache_hits,
        stopped=st.stopped,
    )


class _State:
    def __init__(self, cap: int, provider: str) -> None:
        self.cap = cap
        self.provider = provider
        self.written = self.existing = self.not_applicable = self.no_answer = 0
        self.parse_errors = self.llm_errors = self.calls = self.cache_hits = 0
        self.consecutive_errors = 0
        self.stopped: str | None = None


@dataclass(frozen=True, slots=True)
class _Call:
    text: str
    row: generations_repo.LlmCall


async def _exists(pool: Pool, item: _Item, metric: str, version: int, judge_model: str) -> bool:
    async with pool.connection() as conn:
        return await repo.has_metric_value(
            conn,
            trace_id=item.trace_id,
            metric=metric,
            metric_version=JUDGE_METRIC_VERSION,
            params=_params(judge_model, version),
        )


async def _call(
    llm: LLMClient,
    judge_model: str,
    messages: tuple[Message, ...],
    response_format: dict[str, Any],
    st: _State,
) -> _Call | None:
    """One judge call, or None (and ``st.stopped`` / the error counters set) when the call
    failed. A reply cut off at the token limit counts as a parse error and returns None."""
    if st.calls >= st.cap:
        st.stopped = "call_cap"
        return None
    started = time.perf_counter()
    try:
        done = await llm.complete(
            list(messages),
            judge_model,
            temperature=0.0,
            max_tokens=MAX_TOKENS,
            seed=LLM_SEED,
            response_format=response_format,
        )
    except LLMError as exc:
        log.warning("judge.llm_error", code=exc.code)
        st.llm_errors += 1
        st.consecutive_errors += 1
        if st.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
            st.stopped = "llm_errors"
        return None
    st.consecutive_errors = 0
    if done.cache_hit:
        st.cache_hits += 1
    else:
        st.calls += 1
    usage = done.usage
    row = generations_repo.LlmCall(
        stage="judge",
        provider=st.provider,
        model=judge_model,
        prompt_hash=sha256_hex(
            canonical_json(
                {
                    "model": judge_model,
                    "messages": [{"role": m.role, "content": m.content} for m in messages],
                }
            )
        ),
        input_tokens=None if usage is None else usage.prompt_tokens,
        output_tokens=None if usage is None else usage.completion_tokens,
        first_token_ms=None,
        ms=(time.perf_counter() - started) * 1000.0,
        cost_usd=done.cost_usd,
        cache_hit=done.cache_hit,
    )
    return _Call(done.text, row)


async def _finish(
    pool: Pool,
    item: _Item,
    metric: str,
    version: int,
    model: str,
    value: float | None,
    st: _State,
    call: _Call | None = None,
) -> None:
    """Write the metric row and, when a call was made, its ``llm_calls`` row in one transaction.
    ``value=None`` with a call means the reply was unusable: only the call is recorded."""
    async with pool.connection() as conn, conn.transaction():
        if call is not None:
            await generations_repo.insert_llm_call(conn, item.trace_id, call.row)
        if call is not None and value is None:
            return
        new = await repo.put_metric_value(
            conn,
            trace_id=item.trace_id,
            metric=metric,
            metric_version=JUDGE_METRIC_VERSION,
            params=_params(model, version),
            value=value,
        )
    if new:
        st.written += 1
        if value is None:
            st.not_applicable += 1
    else:
        st.existing += 1


async def _judge_correctness(
    pool: Pool, llm: LLMClient, model: str, item: _Item, question: Question, st: _State
) -> None:
    metric, version = j.CORRECTNESS_METRIC, j.CORRECTNESS_RUBRIC_VERSION
    if await _exists(pool, item, metric, version, model):
        st.existing += 1
        return
    assert item.answer is not None
    if not question.answerable:  # abstention on unanswerable questions is EVAL-10's metric
        await _finish(pool, item, metric, version, model, None, st)
        return
    messages = j.build_correctness_prompt(question.text, question.reference_answer, item.answer)
    call = await _call(llm, model, messages, j.CORRECTNESS_RESPONSE_FORMAT, st)
    if call is None:
        return
    try:
        value: float | None = j.parse_correctness_response(call.text)
    except j.JudgeParseError:
        st.parse_errors += 1
        value = None
    await _finish(pool, item, metric, version, model, value, st, call)


async def _judge_faithfulness(
    pool: Pool, llm: LLMClient, model: str, item: _Item, st: _State
) -> None:
    metric, version = j.FAITHFULNESS_METRIC, j.FAITHFULNESS_RUBRIC_VERSION
    if await _exists(pool, item, metric, version, model):
        st.existing += 1
        return
    assert item.answer is not None
    if is_abstention(item.answer) or not item.chunk_ids:  # nothing to be faithful about
        await _finish(pool, item, metric, version, model, None, st)
        return
    async with pool.connection() as conn:
        found = await build_content.texts_of_chunks(conn, [UUID(c) for c in item.chunk_ids])
    passages: list[tuple[str, str]] = []
    for n, c in enumerate(item.chunk_ids, start=1):
        text = found.get(ChunkId(UUID(c)))
        if text is None:  # as chunks.load_context: a retrieved chunk must exist
            raise LookupError(f"retrieved chunk {c} is missing from the database")
        passages.append((f"c{n}", text))
    messages = j.build_faithfulness_prompt(item.answer, passages)
    call = await _call(llm, model, messages, j.FAITHFULNESS_RESPONSE_FORMAT, st)
    if call is None:
        return
    try:
        value: float | None = j.parse_faithfulness_response(call.text)
    except j.JudgeParseError:
        st.parse_errors += 1
        value = None
    await _finish(pool, item, metric, version, model, value, st, call)
