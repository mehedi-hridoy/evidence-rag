"""The shared question-answering engine (ADR-0032).

``answer_question`` is an async generator of engine events: ``Prepared``, zero or more
``TextDelta``, then one ``Answered``. It never writes to the database; the caller persists.
Closing the generator (or cancelling its consumer) closes the provider stream.
"""

import time
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field

from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.claims import strip_markers
from evidencerag.core.context import approx_tokens, render_prompt, window_history
from evidencerag.core.embedding import Embedder
from evidencerag.core.evaluation.retrieval_metrics import select_within_budget
from evidencerag.core.llm import LLMClient, Message, Usage
from evidencerag.domain.answer import ABSTAIN_PHRASE
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.conversation import Turn
from evidencerag.domain.index_build import IndexBuild
from evidencerag.domain.pipeline import ChatConfig
from evidencerag.domain.retrieval import ContextChunk, Reranker
from evidencerag.domain.trace import (
    Bm25Stage,
    ContextStage,
    GenerateStage,
    Origin,
    RankingStage,
    RerankStage,
    Trace,
)
from evidencerag.services.errors import EngineError
from evidencerag.services.lexical_index import LexicalIndexCache
from evidencerag.services.rerank import rerank_chunks
from evidencerag.services.retrieval import retrieve


@dataclass(frozen=True, slots=True, kw_only=True)
class EngineDeps:
    pool: Pool
    query_embedder: Embedder  # the uncached embedder: questions do not enter the shared cache
    llm: LLMClient
    llm_provider: str = "fake"
    lexical: LexicalIndexCache = field(default_factory=LexicalIndexCache)
    reranker: Reranker | None = None  # required only by configs with rerank.enabled


@dataclass(frozen=True, slots=True, kw_only=True)
class Prepared:
    """Retrieval and context are done; the prompt is ready."""

    vector: RankingStage | None
    bm25: Bm25Stage | None
    fused: RankingStage | None
    rerank: RerankStage | None
    retrieval_ms: float  # retrieval plus loading the chunk texts
    context: ContextStage
    chunks: tuple[ContextChunk, ...]
    prompt_hash: str
    model: str
    messages: tuple[Message, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class TextDelta:
    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Answered:
    text: str
    finish_reason: str
    usage: Usage | None
    cost_usd: float | None
    generate: GenerateStage


EngineEvent = Prepared | TextDelta | Answered


@dataclass(frozen=True, slots=True, kw_only=True)
class EngineResult:
    prepared: Prepared
    answered: Answered


def _ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000.0


def prompt_hash(model: str, messages: Sequence[Message]) -> str:
    doc = {"model": model, "messages": [{"role": m.role, "content": m.content} for m in messages]}
    return sha256_hex(canonical_json(doc))


async def answer_question(
    deps: EngineDeps,
    *,
    origin: Origin,
    config: ChatConfig,
    build: IndexBuild,
    question: str,
    history: Sequence[Turn],
) -> AsyncGenerator[EngineEvent, None]:
    """Retrieve, build the prompt, stream the answer. Errors raise typed exceptions."""
    del origin  # recorded by build_trace; the engine behaves the same for chat and eval
    t0 = time.perf_counter()
    async with deps.pool.connection() as conn:
        retrieved = await retrieve(
            conn,
            build=build,
            query=question,
            config=config.retrieval,
            embedder=deps.query_embedder,
            lexical=deps.lexical,
        )
        try:
            ranked = await chunks_repo.load_context(conn, retrieved.hits)
        except LookupError as exc:
            raise EngineError(str(exc)) from exc
    rerank_stage: RerankStage | None = None
    rr = config.retrieval.rerank
    if rr is not None and rr.enabled:
        if deps.reranker is None:
            raise EngineError("rerank is enabled but no reranker is configured")
        ranked, rerank_stage = await rerank_chunks(deps.reranker, question, ranked, rr)
    retrieval_ms = _ms(t0)

    selected = tuple(select_within_budget(ranked, config.budget_tokens))
    shown = [Turn(role=t.role, text=strip_markers(t.text)) if t.role == "assistant" else t
             for t in history]  # fmt: skip
    kept, dropped = window_history(
        shown,
        max_turns=config.history_max_turns,
        max_tokens=config.history_max_tokens,
        count=approx_tokens,
    )
    messages = render_prompt(kept, selected, question)
    prepared = Prepared(
        vector=retrieved.vector,
        bm25=retrieved.bm25,
        fused=retrieved.fused,
        rerank=rerank_stage,
        retrieval_ms=retrieval_ms,
        context=ContextStage(
            chunks=tuple(c.chunk_id for c in selected),
            history_turns=len(kept),
            dropped_turns=dropped,
            tokens=sum(c.token_count for c in selected),
        ),
        chunks=selected,
        prompt_hash=prompt_hash(config.model, messages),
        model=config.model,
        messages=messages,
    )
    yield prepared

    if not selected:
        yield TextDelta(text=ABSTAIN_PHRASE)
        yield Answered(
            text=ABSTAIN_PHRASE,
            finish_reason="no_context",
            usage=None,
            cost_usd=0.0,
            generate=GenerateStage(
                model=config.model,
                finish_reason="no_context",
                output_chars=len(ABSTAIN_PHRASE),
                first_token_ms=None,
                total_ms=0.0,
            ),
        )
        return

    started = time.perf_counter()
    first_token_ms: float | None = None
    parts: list[str] = []
    final = None
    stream = deps.llm.stream(
        list(messages),
        config.model,
        temperature=config.temperature,
        max_tokens=config.max_output_tokens,
    )
    try:
        async for delta in stream:
            if delta.text:
                if first_token_ms is None:
                    first_token_ms = _ms(started)
                parts.append(delta.text)
                yield TextDelta(text=delta.text)
            if delta.finish_reason is not None:
                final = delta
    finally:
        await stream.aclose()
    if final is None or final.finish_reason is None:
        raise EngineError("LLM stream ended without a finish reason")
    text = "".join(parts)
    yield Answered(
        text=text,
        finish_reason=final.finish_reason,
        usage=final.usage,
        cost_usd=final.cost_usd,
        generate=GenerateStage(
            model=config.model,
            finish_reason=final.finish_reason,
            output_chars=len(text),
            first_token_ms=first_token_ms,
            total_ms=_ms(started),
        ),
    )


async def answer_once(
    deps: EngineDeps,
    *,
    origin: Origin,
    config: ChatConfig,
    build: IndexBuild,
    question: str,
    history: Sequence[Turn],
) -> EngineResult:
    """Drain ``answer_question`` without streaming (evaluation, CLI)."""
    prepared: Prepared | None = None
    answered: Answered | None = None
    events = answer_question(
        deps, origin=origin, config=config, build=build, question=question, history=history
    )
    try:
        async for ev in events:
            if isinstance(ev, Prepared):
                prepared = ev
            elif isinstance(ev, Answered):
                answered = ev
    finally:
        await events.aclose()
    if prepared is None or answered is None:
        raise EngineError("engine ended without Prepared/Answered")
    return EngineResult(prepared=prepared, answered=answered)


def build_trace(
    *,
    origin: Origin,
    build: IndexBuild,
    config: ChatConfig,
    question: str,
    prepared: Prepared | None,
    generate: GenerateStage | None,
) -> Trace:
    """Pure trace assembly used on every path: complete, cancel and fail."""
    return Trace(
        origin=origin,
        build_id=build.id,
        config_hash=config.config_hash,
        query=question,
        vector=None if prepared is None else prepared.vector,
        bm25=None if prepared is None else prepared.bm25,
        fused=None if prepared is None else prepared.fused,
        rerank=None if prepared is None else prepared.rerank,
        context=None if prepared is None else prepared.context,
        generate=generate,
    )
