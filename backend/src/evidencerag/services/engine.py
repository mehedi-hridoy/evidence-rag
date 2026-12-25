"""The shared question-answering engine (ADR-0032).

``answer_question`` is an async generator of engine events: ``Prepared``, zero or more
``TextDelta``, then one ``Answered``. It never writes to the database; the caller persists.
Closing the generator (or cancelling its consumer) closes the provider stream.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field

from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.books import Chapter, book_passages, chapters_of, introduction
from evidencerag.core.claims import strip_markers
from evidencerag.core.context import (
    GENERATION_RESERVE_TOKENS,
    ContextOverflow,
    abstain_phrase,
    approx_tokens,
    fit_history,
    render_prompt,
    window_history,
)
from evidencerag.core.embedding import Embedder
from evidencerag.core.evaluation.retrieval_metrics import select_within_budget
from evidencerag.core.llm import LLMClient, Message, Usage
from evidencerag.core.overview import spread
from evidencerag.core.rewrite import build_rewrite_prompt, parse_rewrite
from evidencerag.domain.answer import LLM_SEED
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.conversation import Turn
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import IndexBuild
from evidencerag.domain.pipeline import ChatConfig
from evidencerag.domain.retrieval import ContextChunk, Hit, Reranker
from evidencerag.domain.trace import (
    Bm25Stage,
    ContextStage,
    GenerateStage,
    Origin,
    RankingStage,
    RerankStage,
    RewriteStage,
    Trace,
    VerifyStage,
)
from evidencerag.domain.verification import Verifier
from evidencerag.services.errors import ContextWindowExceeded, EngineError
from evidencerag.services.lexical_index import LexicalIndexCache
from evidencerag.services.rerank import rerank_chunks
from evidencerag.services.retrieval import Retrieved, retrieve

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class EngineDeps:
    pool: Pool
    query_embedder: Embedder  # the uncached embedder: questions do not enter the shared cache
    llm: LLMClient
    llm_provider: str = "fake"
    rewrite_timeout_s: float = 10.0
    lexical: LexicalIndexCache = field(default_factory=LexicalIndexCache)
    reranker: Reranker | None = None  # required only by configs with rerank.enabled
    verifier: Verifier | None = None  # ANS-4: None skips verification
    multilingual_verifier: Verifier | None = None  # for Bangla answers or contexts (#145)
    verify_timeout_s: float = 10.0
    num_ctx: int = 8192  # the LLM context window (ADR-0041); history is trimmed to fit it


@dataclass(frozen=True, slots=True, kw_only=True)
class RewriteCall:
    prompt_hash: str
    model: str
    usage: Usage | None
    cost_usd: float | None
    ms: float


@dataclass(frozen=True, slots=True, kw_only=True)
class Prepared:
    """Retrieval and context are done; the prompt is ready."""

    vector: RankingStage | None
    bm25: Bm25Stage | None
    fused: RankingStage | None
    rewrite: RewriteStage | None  # None: rewrite disabled
    rewrite_call: RewriteCall | None  # the LLM call to record in llm_calls (ADR-015)
    rerank: RerankStage | None
    retrieval_ms: float  # retrieval plus loading the chunk texts
    context: ContextStage
    chunks: tuple[ContextChunk, ...]
    candidates: tuple[ContextChunk, ...]  # everything ranked; ``chunks`` is the part that fitted
    query: str  # the text searched with: the rewritten question on follow-ups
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
    cache_hit: bool = False  # the generate call was replayed from the LLM cache (eval only)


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


async def _rewrite(
    deps: EngineDeps, config: ChatConfig, history: Sequence[Turn], question: str
) -> tuple[RewriteStage | None, RewriteCall | None]:
    """The ADR-015 stage. None when disabled; ``skipped`` on a first turn; ``fallback`` when the
    call fails, times out or returns something unusable. Cancellation propagates."""
    if not config.rewrite_enabled:
        return None, None
    if not history:
        skipped = RewriteStage(original=question, rewritten=question, latency_ms=0.0, skipped=True)
        return skipped, None
    started = time.perf_counter()
    call: RewriteCall | None = None
    prompt = build_rewrite_prompt(history, question)
    try:
        async with asyncio.timeout(deps.rewrite_timeout_s):
            completion = await deps.llm.complete(
                list(prompt),
                config.model,
                temperature=0.0,
                max_tokens=120,
            )
        call = RewriteCall(
            prompt_hash=prompt_hash(config.model, prompt),
            model=config.model,
            usage=completion.usage,
            cost_usd=completion.cost_usd,
            ms=_ms(started),
        )
        rewritten, fell_back = parse_rewrite(completion.text, question)
    except Exception:  # LLMError, TimeoutError, anything provider-side: retrieval must go on
        logger.warning("query rewrite failed; using the original question", exc_info=True)
        rewritten, fell_back = question, True
    stage = RewriteStage(
        original=question, rewritten=rewritten, latency_ms=_ms(started), fallback=fell_back
    )
    return stage, call


# finish_reason of an overview that read only part of its documents, so the app can say so.
OVERVIEW_PARTIAL = "overview_partial"
# An overview reads and writes up to twice as much as an answer, for about twice the wait.
OVERVIEW_FACTOR = 2
# Bangla needs about twice as many tokens in the LLM as in the embedder that counted them, so the
# passages may take at most this part of the prompt's room.
OVERVIEW_WINDOW_SHARE = 1 / 3


@dataclass(frozen=True, slots=True, kw_only=True)
class OverviewOf:
    """What an overview is about: whole documents, or one chapter of one document."""

    documents: tuple[DocumentId, ...]
    chapter: Chapter | None = None


async def _read_across(
    deps: EngineDeps, config: ChatConfig, build: IndexBuild, about: OverviewOf
) -> tuple[Retrieved, list[ContextChunk], bool]:
    """Passages from start to end of what the overview is about; the flag says whether any were
    left out."""
    room = deps.num_ctx - max(GENERATION_RESERVE_TOKENS, config.max_output_tokens * OVERVIEW_FACTOR)
    budget = min(config.budget_tokens * OVERVIEW_FACTOR, int(room * OVERVIEW_WINDOW_SHARE))
    async with deps.pool.connection() as conn:
        passages = await chunks_repo.in_reading_order(conn, build.id, about.documents)
        if about.chapter is not None:
            passages = [p for p in passages if about.chapter.start <= p.start < about.chapter.end]
        fits = sum(p.token_count for p in passages) <= budget
        stored = None
        if not fits and about.chapter is None and len(about.documents) == 1:
            stored = await documents_repo.get_text_and_sections(conn, about.documents[0])
        if stored is None:
            picked = spread([p.token_count for p in passages], budget)
        else:
            text, sections = stored
            picked = book_passages(
                [(p.start, p.token_count) for p in passages],
                budget,
                introduction=introduction(text, sections),
                chapters=[c.start for c in chapters_of(sections)],
            )
        hits = [Hit(chunk_id=passages[at].id, rank=i + 1, score=0.0) for i, at in enumerate(picked)]
        ranked = await chunks_repo.load_context(conn, hits)
    nothing_ranked = Retrieved(hits=hits, vector=None, bm25=None, fused=None)
    return nothing_ranked, ranked, len(picked) < len(passages)


async def answer_question(
    deps: EngineDeps,
    *,
    origin: Origin,
    config: ChatConfig,
    build: IndexBuild,
    question: str,
    history: Sequence[Turn],
    seed: int = LLM_SEED,
    overview_of: OverviewOf | None = None,
) -> AsyncGenerator[EngineEvent, None]:
    """Retrieve, build the prompt, stream the answer. Errors raise typed exceptions.

    ``seed`` is sent to the LLM and recorded in the trace; regenerates pass a distinct one.
    ``overview_of``: read across a document or chapter instead of searching. Chat only."""
    del origin  # recorded by build_trace; the engine behaves the same for chat and eval
    shown = [Turn(role=t.role, text=strip_markers(t.text), id=t.id) if t.role == "assistant" else t
             for t in history]  # fmt: skip
    kept, dropped = window_history(
        shown,
        max_turns=config.history_max_turns,
        max_tokens=config.history_max_tokens,
        count=approx_tokens,
    )
    dropped_ids = tuple(str(t.id) for t in shown[: len(shown) - len(kept)] if t.id is not None)
    overview = overview_of is not None
    chapter = None if overview_of is None else overview_of.chapter
    chapter_title = None if chapter is None else chapter.title
    partial = False
    max_output = config.max_output_tokens * (OVERVIEW_FACTOR if overview else 1)
    if overview:  # about the document, not about the conversation
        kept, dropped, dropped_ids = [], 0, ()
        rewrite, rewrite_call = None, None
    else:
        rewrite, rewrite_call = await _rewrite(deps, config, kept, question)
    query = question if rewrite is None else rewrite.rewritten
    t0 = time.perf_counter()
    if overview_of is not None:
        retrieved, ranked, partial = await _read_across(deps, config, build, overview_of)
    else:
        async with deps.pool.connection() as conn:
            retrieved = await retrieve(
                conn,
                build=build,
                query=query,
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
    if rr is not None and rr.enabled and not overview:
        if deps.reranker is None:
            raise EngineError("rerank is enabled but no reranker is configured")
        # Rerank with the query retrieval used (the rewritten one on follow-ups, CHAT-2).
        ranked, rerank_stage = await rerank_chunks(deps.reranker, query, ranked, rr)
    retrieval_ms = _ms(t0)

    selected = (
        tuple(ranked) if overview else tuple(select_within_budget(ranked, config.budget_tokens))
    )
    try:
        fitted = fit_history(
            kept,
            selected,
            question,
            num_ctx=deps.num_ctx,
            reserve=max(GENERATION_RESERVE_TOKENS, max_output),
            overview=overview,
            sample=partial,
            chapter=chapter_title,
        )
    except ContextOverflow as exc:
        raise ContextWindowExceeded(str(exc)) from exc
    if len(fitted) < len(kept):  # the context window, not the history cap, dropped more turns
        kept = fitted
        dropped = len(shown) - len(kept)
        dropped_ids = tuple(str(t.id) for t in shown[:dropped] if t.id is not None)
    messages = render_prompt(
        kept, selected, question, overview=overview, sample=partial, chapter=chapter_title
    )
    prepared = Prepared(
        vector=retrieved.vector,
        bm25=retrieved.bm25,
        fused=retrieved.fused,
        rewrite=rewrite,
        rewrite_call=rewrite_call,
        rerank=rerank_stage,
        retrieval_ms=retrieval_ms,
        context=ContextStage(
            chunks=tuple(c.chunk_id for c in selected),
            history_turns=len(kept),
            dropped_turns=dropped,
            tokens=sum(c.token_count for c in selected),
            dropped_message_ids=dropped_ids,
        ),
        chunks=selected,
        candidates=tuple(ranked),
        query=query,
        prompt_hash=prompt_hash(config.model, messages),
        model=config.model,
        messages=messages,
    )
    yield prepared

    if not selected:
        phrase = abstain_phrase(question)
        yield TextDelta(text=phrase)
        yield Answered(
            text=phrase,
            finish_reason="no_context",
            usage=None,
            cost_usd=0.0,
            generate=GenerateStage(
                model=config.model,
                finish_reason="no_context",
                output_chars=len(phrase),
                first_token_ms=None,
                total_ms=0.0,
                seed=seed,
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
        max_tokens=max_output,
        seed=seed,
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
    # A cut-off answer stays "length": that matters more than what was read.
    finish_reason = final.finish_reason
    if partial and finish_reason != "length":
        finish_reason = OVERVIEW_PARTIAL
    yield Answered(
        text=text,
        finish_reason=finish_reason,
        usage=final.usage,
        cost_usd=final.cost_usd,
        cache_hit=final.cache_hit,
        generate=GenerateStage(
            model=config.model,
            finish_reason=finish_reason,
            output_chars=len(text),
            first_token_ms=first_token_ms,
            total_ms=_ms(started),
            seed=seed,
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
    verify: VerifyStage | None = None,
) -> Trace:
    """Pure trace assembly used on every path: complete, cancel and fail."""
    rewrite = None if prepared is None else prepared.rewrite
    rewritten = (
        rewrite.rewritten if rewrite and not rewrite.skipped and not rewrite.fallback else None
    )
    return Trace(
        origin=origin,
        build_id=build.id,
        config_hash=config.config_hash,
        query=question,
        rewritten_query=rewritten,
        rewrite=rewrite,
        vector=None if prepared is None else prepared.vector,
        bm25=None if prepared is None else prepared.bm25,
        fused=None if prepared is None else prepared.fused,
        rerank=None if prepared is None else prepared.rerank,
        context=None if prepared is None else prepared.context,
        generate=generate,
        verify=verify,
    )
