"""Resumable run executor: retrieval-only (WB-1, ADR-0028 §5-6) and answer mode (ADR-0040).

A run is one pipeline config over one golden split: exactly one trace per question.
``start_run`` freezes the question list (all ``run_items`` pending) in one transaction.
``execute_run`` takes a session advisory lock (one runner per run), then for each pending
item, in ``question_id`` order, writes the trace and marks the item ``done`` in ONE
transaction. A per-question error marks the item ``failed`` and the run goes on. A crash
loses at most the item in flight; ``resume`` repeats this for the items still pending.

Answer mode (``mode="answer"``, #124) runs ``engine.answer_once`` plus ``verify_answer`` per
item and writes the trace and its ``llm_calls`` rows in the same transaction. Core-list code
(run executor) written by an agent under the user's waiver of 2026-12-12.
"""

import asyncio
import dataclasses
import logging
import platform
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib import metadata
from typing import Any, Literal, cast
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.golden import GoldenSet
from evidencerag.adapters.storage import build_content, pipeline_configs
from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage import index_builds as builds_repo
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.generations import LlmCall
from evidencerag.core.embedding import Embedder
from evidencerag.core.evaluation.retrieval_metrics import select_within_budget
from evidencerag.core.evaluation.split import Split
from evidencerag.core.lexical.tokenize import TOKENIZER_VERSION
from evidencerag.core.llm import LLMClient, LLMError
from evidencerag.domain.ids import IndexBuildId, QuestionId, RunId
from evidencerag.domain.index_build import BuildStatus, IndexBuild
from evidencerag.domain.pipeline import (
    ChatConfig,
    MultilingualVerifyConfig,
    RetrievalConfig,
    VerifyConfig,
    normalized_config_hash,
)
from evidencerag.domain.question import Question
from evidencerag.domain.retrieval import Reranker
from evidencerag.domain.trace import ContextStage, RerankStage, Trace, VerifyStage
from evidencerag.domain.verification import Verifier
from evidencerag.services.call_budget import DEFAULT_MAX_LLM_CALLS, CallBudget
from evidencerag.services.engine import EngineDeps, answer_once, build_trace
from evidencerag.services.errors import (
    BuildNotFound,
    BuildNotReady,
    CostCapExceeded,
    InvalidPipelineConfig,
    RunBusy,
    RunMismatch,
    RunNotFound,
    VerifierUnavailable,
)
from evidencerag.services.lexical_index import LexicalIndexCache
from evidencerag.services.rerank import rerank_chunks
from evidencerag.services.retrieval import retrieve
from evidencerag.services.verify import to_llm_call, verify_answer

logger = logging.getLogger(__name__)
Conn = AsyncConnection[TupleRow]

MAX_ERROR_CHARS = 500
Mode = Literal["retrieval", "answer"]
LLM_RETRY_DELAYS_S = (2.0, 8.0)  # retryable LLMError: 2 retries


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedConfig:
    retrieval: RetrievalConfig
    body: dict[str, Any]  # normalized
    config_hash: str


def parse_retrieval_config(body: dict[str, Any]) -> ParsedConfig:
    """Validate with the shared strict parser; returns the config, normalized body and its hash."""
    try:
        normalized, config_hash = normalized_config_hash(body)
    except ValueError as exc:
        raise InvalidPipelineConfig(f"config: {exc}") from exc
    return ParsedConfig(
        retrieval=RetrievalConfig.from_normalized(normalized),
        body=normalized,
        config_hash=config_hash,
    )


def _environment(golden: GoldenSet) -> dict[str, Any]:
    return {
        "golden_sha256": golden.sha256,
        "python": platform.python_version(),
        "tokenizer_version": TOKENIZER_VERSION,
        "numpy": metadata.version("numpy"),
        "psycopg": metadata.version("psycopg"),
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class RunOutcome:
    run_id: RunId
    status: str  # completed | incomplete
    done: int  # items finished in this call
    failed: int  # items failed in this call
    unfinished: int  # items still pending or failed afterwards


async def _ready_build(conn: Conn, build_id: UUID) -> IndexBuild:
    build = await builds_repo.get(conn, build_id)
    if build is None:
        raise BuildNotFound(f"Build {build_id} not found")
    if build.status != BuildStatus.READY:
        raise BuildNotReady(f"Build {build_id} is not ready")
    return build


async def start_run(
    pool: Pool,
    *,
    build_id: UUID,
    config_body: dict[str, Any],
    golden: GoldenSet,
    split: Split,
    git_commit: str,
    config_name: str = "run",
    environment: dict[str, Any] | None = None,
    mode: Mode = "retrieval",
    verifier: Verifier | None = None,
    multilingual_verifier: Verifier | None = None,
    llm: LLMClient | None = None,
    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS,
    question_ids: Sequence[str] | None = None,
) -> RunId:
    """Create the run and its pending items. Does not execute anything.

    The config body is stored in ``pipeline_configs`` (idempotent), so ``runs.config_hash``
    always names a stored config (ADR-0028 §1). An answer run needs ``model`` in the config and
    records the verifier identities and the LLM cache namespace, which a resume must match.
    ``multilingual_verifier`` is required exactly when the config has ``verify.multilingual``.
    """
    parsed = parse_retrieval_config(config_body)
    config_body, config_hash = parsed.body, parsed.config_hash
    questions = golden.split(split)
    if question_ids is not None:  # a subset of the split, never beyond it (ADR-0024)
        wanted = set(question_ids)
        questions = [q for q in questions if q.id in wanted]
        if len(questions) != len(wanted):
            raise InvalidPipelineConfig(f"question ids outside the {split.value!r} split")
    mode_env: dict[str, Any] = {}
    if mode == "answer":
        chat = _chat_config(parsed)
        _check_verifiers(chat.verify, verifier, multilingual_verifier)
        _check_cost_cap(chat, len(questions), max_llm_calls, "new run")
        mode_env = {
            "verifier": None if verifier is None else _plain(verifier.identity),
            "llm_namespace": _namespace(llm),
        }
        if multilingual_verifier is not None:
            mode_env["multilingual_verifier"] = _plain(multilingual_verifier.identity)
    elif "verify" in parsed.body:
        raise RunMismatch("a retrieval run cannot have a verify block; use answer mode")
    if not questions:
        raise InvalidPipelineConfig(f"golden split {split.value!r} has no questions")
    async with pool.connection() as conn:
        build = await _ready_build(conn, build_id)
        async with conn.transaction():
            await pipeline_configs.insert_or_get(conn, name=config_name, body=config_body)
        return await repo.create_run(
            conn,
            build_id=build.id,
            config_hash=config_hash,
            dataset=golden.dataset,
            dataset_version=golden.version,
            split=split.value,
            git_commit=git_commit,
            environment={**_environment(golden), **(environment or {}), **mode_env},
            questions=questions,
            mode=mode,
        )


async def execute_run(
    pool: Pool,
    *,
    run_id: UUID,
    config_body: dict[str, Any],
    golden: GoldenSet,
    embedder: Embedder,
    git_commit: str,
    retry_failed: bool = False,
    build_id: UUID | None = None,
    split: Split | None = None,
    lexical: LexicalIndexCache | None = None,
    reranker: Reranker | None = None,
    mode: Mode = "retrieval",
    engine: EngineDeps | None = None,
    verifier: Verifier | None = None,
    max_llm_calls: int = DEFAULT_MAX_LLM_CALLS,
    verify_timeout_s: float | None = None,
    budget: CallBudget | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> RunOutcome:
    """Process the pending (and with ``retry_failed`` the failed) items of a run.

    Answer mode needs ``engine`` (its ``llm`` should be a ``CachedLLMClient``; its embedder,
    lexical cache and reranker are replaced by the ones given here) and, when the config has a
    ``verify`` block, the matching ``verifier`` (plus ``engine.multilingual_verifier`` when the
    block has ``multilingual``). It refuses with ``CostCapExceeded`` when the
    upper-bound estimate of uncached calls exceeds ``max_llm_calls`` and stops mid-run when the
    cap is reached. A ``budget`` given by the caller is used (and updated) instead of a fresh
    one built from ``max_llm_calls``, so several executions can share one cap.
    ``sleep`` is injectable so retry tests stay fast.

    Used for the first execution and for every resume. Refuses (``RunMismatch``) when the run's
    config hash, dataset, version, golden file hash or git commit differ from the ones given
    here, when ``build_id`` or ``split`` are given and differ, or when the embedder is not the
    one the build was made with.
    """
    parsed = parse_retrieval_config(config_body)
    config, config_hash = parsed.retrieval, parsed.config_hash
    if config.rerank is not None and config.rerank.enabled and reranker is None:
        raise ValueError("config enables rerank but no reranker was given")
    answer: _AnswerSetup | None = None
    if mode == "answer":
        if engine is None:
            raise ValueError("answer mode needs an engine")
        if verify_timeout_s is None:
            raise ValueError("answer mode needs verify_timeout_s (Settings.eval_verify_timeout_s)")
        chat = _chat_config(parsed)
        _check_verifiers(chat.verify, verifier, engine.multilingual_verifier)
        answer = _AnswerSetup(
            engine=dataclasses.replace(
                engine,
                query_embedder=embedder,
                lexical=lexical or engine.lexical,
                reranker=reranker or engine.reranker,
                verifier=None,
            ),
            chat=chat,
            verifier=verifier,
            max_llm_calls=max_llm_calls,
            verify_timeout_s=verify_timeout_s,
            llm_namespace=_namespace(engine.llm),
            sleep=sleep,
            budget=budget or CallBudget(max_llm_calls),
        )
    elif "verify" in parsed.body:
        raise RunMismatch("a retrieval run cannot have a verify block; use answer mode")
    # One dedicated connection: the advisory lock is per session, so it dies with it.
    async with pool.connection() as conn:
        await conn.set_autocommit(True)
        try:
            return await _execute(
                conn,
                run_id,
                config,
                config_hash,
                golden,
                embedder,
                git_commit,
                retry_failed,
                build_id,
                split,
                lexical or LexicalIndexCache(),
                reranker,
                mode,
                answer,
            )
        finally:
            try:
                await repo.unlock_all(conn)
                await conn.set_autocommit(False)
            except BaseException:
                await conn.close()  # a session lock must never go back to the pool


async def _execute(
    conn: Conn,
    run_id: UUID,
    config: RetrievalConfig,
    config_hash: str,
    golden: GoldenSet,
    embedder: Embedder,
    git_commit: str,
    retry_failed: bool,
    build_id: UUID | None,
    split: Split | None,
    lexical: LexicalIndexCache,
    reranker: Reranker | None,
    mode: Mode,
    answer: "_AnswerSetup | None",
) -> RunOutcome:
    run = await repo.get_run(conn, run_id)
    if run is None:
        raise RunNotFound(f"Run {run_id} not found")
    mismatches = [
        name
        for name, ours, theirs in (
            ("config_hash", config_hash, run.config_hash),
            ("git_commit", git_commit, run.git_commit),
            ("dataset", golden.dataset, run.dataset),
            ("dataset_version", golden.version, run.dataset_version),
        )
        if ours != theirs
    ]
    if mode != run.mode:
        mismatches.append(f"mode ({run.mode}, not {mode})")
    if answer is not None:
        for key, ours in (
            ("verifier", None if answer.verifier is None else _plain(answer.verifier.identity)),
            ("llm_namespace", answer.llm_namespace),
        ):
            if key in run.environment and run.environment[key] != ours:
                mismatches.append(key)
        # Stored only when configured; an older run without it never used one, so no resume.
        other = answer.engine.multilingual_verifier
        theirs = run.environment.get("multilingual_verifier")
        if theirs != (None if other is None else _plain(other.identity)):
            mismatches.append(
                "multilingual_verifier (none recorded; start a new run)"
                if theirs is None
                else "multilingual_verifier"
            )
    if build_id is not None and build_id != run.build_id:
        mismatches.append("build_id")
    if split is not None and split.value != run.split:
        mismatches.append("split")
    stored_tokenizer = run.environment.get("tokenizer_version")
    if stored_tokenizer is not None and stored_tokenizer != TOKENIZER_VERSION:
        mismatches.append("tokenizer_version")
    stored_sha = run.environment.get("golden_sha256")
    if golden.sha256 and stored_sha and golden.sha256 != stored_sha:
        mismatches.append("golden file contents")
    if mismatches:
        raise RunMismatch(f"Run {run_id} was made with a different {', '.join(mismatches)}")
    if not await repo.try_lock_run(conn, run_id):
        raise RunBusy(f"Run {run_id} is being executed by another runner")
    build = await _ready_build(conn, run.build_id)
    if (embedder.model_id, embedder.revision) != (build.embed_model, build.embed_revision):
        raise RunMismatch(
            f"Embedder {embedder.model_id}@{embedder.revision} differs from the build's "
            f"{build.embed_model}@{build.embed_revision}"
        )
    by_id = {q.id: q for q in golden.questions}

    todo = await repo.pending_question_ids(conn, run.id, include_failed=retry_failed)
    unknown = [q for q in todo if QuestionId(q) not in by_id]
    if unknown:
        raise RunMismatch(f"Golden set has no question(s) {unknown[:5]} of run {run_id}")
    if not todo and run.status == "completed":
        return RunOutcome(run_id=run.id, status="completed", done=0, failed=0, unfinished=0)
    if answer is not None:
        _check_cost_cap(answer.chat, len(todo), answer.max_llm_calls, f"run {run_id}")
    await repo.set_run_running(conn, run.id)

    done = failed = 0
    budget = answer.budget if answer is not None else CallBudget()
    for question_id in todo:
        if answer is not None and (budget.tripped or budget.exhausted):
            logger.warning(
                "run %s stopped: %d consecutive failures, %d uncached calls",
                run.id,
                budget.consecutive,
                budget.used,
            )
            break
        try:
            if answer is None:
                trace = await _answer(
                    conn,
                    build,
                    config,
                    run.config_hash,
                    by_id[QuestionId(question_id)],
                    embedder,
                    lexical,
                    reranker,
                )
                await repo.complete_item(conn, run.id, question_id, trace)
            else:
                trace, calls = await _answer_item(
                    answer, build, run.id, question_id, by_id[QuestionId(question_id)], budget
                )
                await repo.complete_item(conn, run.id, question_id, trace, calls)
            done += 1
            budget.success()
        except Exception as exc:  # per-question isolation; BaseException (crash) propagates
            code = (
                exc.code
                if isinstance(exc, LLMError)
                else "verifier_unavailable"
                if isinstance(exc, VerifierUnavailable)
                else type(exc).__name__
            )
            message = (
                f"{code}: {exc}"[:MAX_ERROR_CHARS]
                .replace("\x00", "")
                .encode("utf-8", "replace")
                .decode("utf-8")
            )
            logger.warning("run %s question %s failed: %s", run.id, question_id, message)
            await repo.fail_item(conn, run.id, question_id, message)
            failed += 1
            budget.failure()

    unfinished = await repo.count_unfinished(conn, run.id)
    status = "completed" if unfinished == 0 else "incomplete"
    await repo.finish_run(conn, run.id, status)
    return RunOutcome(run_id=run.id, status=status, done=done, failed=failed, unfinished=unfinished)


async def _answer(
    conn: Conn,
    build: IndexBuild,
    config: RetrievalConfig,
    config_hash: str,
    question: Question,
    embedder: Embedder,
    lexical: LexicalIndexCache,
    reranker: Reranker | None,
) -> Trace:
    retrieved = await retrieve(
        conn, build=build, query=question.text, config=config, embedder=embedder, lexical=lexical
    )
    spans = await build_content.chunk_spans(conn, [h.chunk_id for h in retrieved.hits])
    ranked = [spans[h.chunk_id] for h in retrieved.hits]
    rerank_stage: RerankStage | None = None
    rr = config.rerank
    if rr is not None and rr.enabled:
        assert reranker is not None  # checked in execute_run
        # Same text source as the chat engine (chunks_repo.load_context), so runs measure it.
        texts = await chunks_repo.load_context(conn, retrieved.hits)
        reranked, rerank_stage = await rerank_chunks(reranker, question.text, texts, rr)
        ranked = [spans[c.chunk_id] for c in reranked]
    selected = select_within_budget(ranked, config.budget_tokens)
    return Trace(
        origin="eval",
        build_id=IndexBuildId(build.id),
        config_hash=config_hash,
        query=question.text,
        vector=retrieved.vector,
        bm25=retrieved.bm25,
        fused=retrieved.fused,
        language_floor=retrieved.language_floor,
        rerank=rerank_stage,
        context=ContextStage(
            chunks=tuple(c.id for c in selected),
            history_turns=0,
            dropped_turns=0,
            tokens=sum(c.token_count for c in selected),
        ),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class _AnswerSetup:
    engine: EngineDeps
    chat: ChatConfig
    verifier: Verifier | None
    max_llm_calls: int
    verify_timeout_s: float
    llm_namespace: str | None
    sleep: Callable[[float], Awaitable[None]]
    budget: CallBudget


def _namespace(llm: LLMClient | None) -> str | None:
    """The replay-cache namespace, read from the client itself so it cannot drift."""
    ns = getattr(llm, "namespace", None)
    return ns if isinstance(ns, str) else None


def _chat_config(parsed: ParsedConfig) -> ChatConfig:
    try:
        return ChatConfig.from_body(parsed.body, parsed.config_hash)
    except ValueError as exc:  # no model
        raise InvalidPipelineConfig(f"answer mode: {exc}") from exc


def _uses_llm_verifier(cfg: VerifyConfig | None) -> bool:
    if cfg is None:
        return False
    return cfg.kind == "llm" or (cfg.multilingual is not None and cfg.multilingual.kind == "llm")


def calls_per_item(config_body: dict[str, Any]) -> int:
    """Worst-case uncached LLM calls per question: 1 per answer, +1 for an llm verifier."""
    parsed = parse_retrieval_config(config_body)
    return 1 + int(_uses_llm_verifier(_chat_config(parsed).verify))


def _check_cost_cap(chat: ChatConfig, pending: int, cap: int, what: str) -> None:
    """Refuse when the upper bound of uncached calls (1 per answer, +1 for an llm verifier)
    exceeds the cap. Cache hits make the real number lower, never higher."""
    per_item = 1 + int(_uses_llm_verifier(chat.verify))
    if pending * per_item > cap:
        raise CostCapExceeded(
            f"{what}: up to {pending * per_item} uncached LLM calls ({pending} questions x"
            f" {per_item}) exceed the cap of {cap}"
        )


def _plain(value: Any) -> Any:
    """JSON-plain copy of a verifier identity (mappings to dicts), for storing and comparing."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def _check_verifiers(
    cfg: VerifyConfig | None, verifier: Verifier | None, multilingual: Verifier | None
) -> None:
    """The verifiers handed in must be the ones the ``verify`` block names (RunMismatch)."""
    if cfg is None:
        if verifier is not None or multilingual is not None:
            raise RunMismatch("a verifier was given but the config has no verify block")
        return
    if verifier is None:
        raise RunMismatch("the config has a verify block but no verifier was given")
    _check_identity(cfg, verifier, "verifier")
    if cfg.multilingual is None:
        if multilingual is not None:
            raise RunMismatch("a multilingual verifier was given but the config has none")
    elif multilingual is None:
        raise RunMismatch("the config has verify.multilingual but no multilingual verifier")
    else:
        _check_identity(cfg.multilingual, multilingual, "multilingual verifier")


def _check_identity(
    cfg: VerifyConfig | MultilingualVerifyConfig, verifier: Verifier, label: str
) -> None:
    ident = verifier.identity
    if ident.get("verifier") != cfg.kind:
        raise RunMismatch(f"{label} {ident.get('verifier')!r} differs from config {cfg.kind!r}")
    if cfg.kind == "llm" and cfg.model is not None and ident.get("model") != cfg.model:
        raise RunMismatch(f"{label} model {ident.get('model')!r} differs from {cfg.model!r}")
    wanted = {
        "supported": cfg.supported_threshold,
        "misattributed": cfg.misattributed_threshold,
    }
    have = ident.get("thresholds") or {}
    for key, value in wanted.items():
        if value is not None and have.get(key) != value:
            raise RunMismatch(f"{label} {key} threshold {have.get(key)!r} differs from {value}")


async def _generate(setup: _AnswerSetup, build: IndexBuild, text: str) -> Any:
    """``answer_once`` with 2 retries (2 s, 8 s) on a retryable ``LLMError``."""
    delays = iter(LLM_RETRY_DELAYS_S)
    while True:
        try:
            return await answer_once(
                setup.engine,
                origin="eval",
                config=setup.chat,
                build=build,
                question=text,
                history=(),
            )
        except LLMError as exc:
            delay = next(delays, None)
            if not exc.retryable or delay is None:
                raise
            logger.warning("llm call failed (%s); retrying in %.0f s", exc.code, delay)
            await setup.sleep(delay)


async def _answer_item(
    setup: _AnswerSetup,
    build: IndexBuild,
    run_id: UUID,
    question_id: str,
    question: Question,
    budget: CallBudget,
) -> tuple[Trace, list[LlmCall]]:
    """Generate, verify and assemble the trace plus its ``llm_calls`` rows (not yet written)."""
    result = await _generate(setup, build, question.text)
    prepared, answered = result.prepared, result.answered
    calls: list[LlmCall] = []
    if answered.finish_reason != "no_context":  # nothing was called
        budget.count(answered.cache_hit)
        usage = answered.usage
        calls.append(
            LlmCall(
                stage="generate",
                provider=setup.engine.llm_provider,
                model=prepared.model,
                prompt_hash=prepared.prompt_hash,
                input_tokens=None if usage is None else usage.prompt_tokens,
                output_tokens=None if usage is None else usage.completion_tokens,
                first_token_ms=answered.generate.first_token_ms,
                ms=answered.generate.total_ms,
                cost_usd=answered.cost_usd,
                cache_hit=answered.cache_hit,
            )
        )
    generate = dataclasses.replace(
        answered.generate, prompt_hash=prepared.prompt_hash, text=answered.text
    )
    verify: VerifyStage | None = None
    if setup.verifier is not None:
        vr = await verify_answer(
            setup.verifier,
            answered.text,
            prepared.chunks,
            multilingual=setup.engine.multilingual_verifier,
            timeout_s=setup.verify_timeout_s,
            log_extra={"run_id": str(run_id), "question_id": question_id},
        )
        if vr.call is not None:
            budget.count(vr.call.cache_hit)
            calls.append(to_llm_call(vr.call, setup.engine.llm_provider))
        ident = vr.identity
        thresholds = ident.get("thresholds")
        verify = dataclasses.replace(
            vr.stage,
            thresholds=None
            if not thresholds
            else tuple(
                sorted(
                    (str(k), float(v)) for k, v in cast("Mapping[str, float]", thresholds).items()
                )
            ),
            prompt_version=cast("int | None", ident.get("prompt_version")),
            error=vr.error,
            verdicts=vr.verdicts,
        )
    trace = build_trace(
        origin="eval",
        build=build,
        config=setup.chat,
        question=question.text,
        prepared=prepared,
        generate=generate,
        verify=verify,
    )
    return trace, calls
