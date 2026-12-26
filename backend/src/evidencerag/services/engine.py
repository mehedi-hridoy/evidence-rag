"""The shared question-answering engine (ADR-0032).

``answer_question`` is an async generator of engine events: ``Prepared``, zero or more
``TextDelta``, then one ``Answered``. It never writes to the database; the caller persists.
Closing the generator (or cancelling its consumer) closes the provider stream.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace

from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.books import Chapter, book_passages, chapters_of, introduction
from evidencerag.core.claims import forgotten_citation, strip_markers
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
from evidencerag.core.general import (
    GENERAL,
    MAX_TITLES,
    build_general_prompt,
    build_route_prompt,
    is_bare_topic,
    is_general,
)
from evidencerag.core.language import is_banglish, text_language
from evidencerag.core.llm import LLMClient, LLMError, Message, Usage
from evidencerag.core.overview import spread
from evidencerag.core.retrieval.rrf import rrf
from evidencerag.core.retrieval.scope import Chosen, choose
from evidencerag.core.rewrite import (
    build_rewrite_prompt,
    build_translation_prompt,
    parse_rewrite,
)
from evidencerag.domain.answer import (
    LLM_SEED,
    could_be_abstention,
    is_abstention,
    is_looping,
)
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.conversation import Turn
from evidencerag.domain.ids import ChunkId, DocumentId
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
from evidencerag.domain.trace import Hit as TraceHit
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
    # ADR-0065: below this best similarity, chat asks the model if a message is about the files at
    # all. None: every message is. The value belongs to the embedder.
    general_below: float | None = None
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
    general: bool = False  # answered from the model's own knowledge (ADR-0065)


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
            model=completion.model,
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
# Short, but a laptop reads and writes slowly.
TRANSLATE_TIMEOUT_S = 40.0
# The last chance before a refusal reads a little more than the first look.
SECOND_LOOK_FACTOR = 1.5
ROUTE_TIMEOUT_S = 15.0
GENERAL_HISTORY = 4  # turns shown to the model for a message that is not about the files
TRANSLATE_FROM = 5  # passages that show which language the documents are in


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
            # A whole book is searched for its introduction: not on the event loop.
            picked = book_passages(
                [(p.start, p.token_count) for p in passages],
                budget,
                introduction=await asyncio.to_thread(introduction, text, sections),
                chapters=[c.start for c in chapters_of(sections)],
            )
        hits = [Hit(chunk_id=passages[at].id, rank=i + 1, score=0.0) for i, at in enumerate(picked)]
        ranked = await chunks_repo.load_context(conn, hits)
    nothing_ranked = Retrieved(hits=hits, vector=None, bm25=None, fused=None)
    return nothing_ranked, ranked, len(picked) < len(passages)


@dataclass(frozen=True, slots=True)
class _Reading:
    ranked: list[ContextChunk]
    why: dict[ChunkId, str]
    places: dict[ChunkId, int]


async def _choose_what_to_read(
    deps: EngineDeps, config: ChatConfig, build: IndexBuild, query: str, retrieved: Retrieved
) -> _Reading | None:
    """The passages to read, then the rest of the ranking; and why each was chosen (ADR-0070).
    None on any failure: the ranking alone is a good answer too."""
    try:
        async with deps.pool.connection() as conn:
            index = await deps.lexical.get(conn, build.id, "none")
            passages = await chunks_repo.outline(conn, build.id)

        def work() -> list[Chosen]:
            ranking = [h.chunk_id for h in retrieved.hits]
            rare = index.rare_words(query)
            return choose(query, passages, ranking, rare, budget=config.budget_tokens)

        chosen = await asyncio.to_thread(work)
        why: dict[ChunkId, str] = {c.id: c.reason for c in chosen}
        score = {h.chunk_id: h.score for h in retrieved.hits}
        order = [c.id for c in chosen] + [c for c in score if c not in why]
        hits = [Hit(chunk_id=c, rank=n, score=score.get(c, 0.0)) for n, c in enumerate(order, 1)]
        async with deps.pool.connection() as conn:
            ranked = await chunks_repo.load_context(conn, hits)
        return _Reading(ranked, why, {p.id: i for i, p in enumerate(passages)})
    except Exception:
        logger.warning("choosing passages failed; using the ranking", exc_info=True)
        return None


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
    chat_rules: bool = False,
    several_files: bool = False,
    filenames: Sequence[str] = (),
) -> AsyncGenerator[EngineEvent, None]:
    """Retrieve, build the prompt, stream the answer. Errors raise typed exceptions.

    ``seed`` is sent to the LLM and recorded in the trace; regenerates pass a distinct one.
    ``overview_of``: read across a document or chapter instead of searching. Chat only.
    ``chat_rules``: for chat, never for evaluation. Before refusing, read the next passages once: a
    second ``Prepared`` then replaces the first. End an answer that repeats itself (both ADR-0062).
    Translate a question typed in Latin-letter Bangla, and with ``several_files`` name the file of
    each passage (both ADR-0063). With ``filenames``, a message that is not about the files is
    answered from the model's own knowledge, without passages (ADR-0065)."""
    del origin  # recorded by build_trace; the engine behaves the same for chat and eval
    shown = [replace(t, text=strip_markers(t.text)) if t.role == "assistant" else t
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
    translation: str | None = None
    general = False
    turns = kept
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
        # Words of the question that are in the files outweigh the model's guess.
        general = chat_rules and await _is_general(
            deps,
            config,
            query,
            retrieved,
            filenames,
            bare=is_bare_topic(question) and is_bare_topic(query),
        )
        if general and await _mostly_missing(deps, build, query):
            async with aclosing(
                _answer_generally(
                    deps, config, retrieved, rewrite, rewrite_call, question, query, kept, seed, t0
                )
            ) as pieces:
                async for piece in pieces:
                    yield piece
            return
        # What the model said from its own knowledge must not look like it came from a passage.
        turns, kept = kept, [t for t in kept if not t.general]
        if len(kept) < len(turns):
            dropped = len(shown) - len(kept)
            left = {t.id for t in kept}
            dropped_ids = tuple(str(t.id) for t in shown if t.id is not None and t.id not in left)
        if chat_rules and is_banglish(query):
            # Search finds little for it; the passages found still tell the documents' language.
            t1 = time.perf_counter()
            translation = await _translate(deps, config, query, ranked[:TRANSLATE_FROM])
            if translation is not None:
                query = translation
                rewrite = RewriteStage(original=question, rewritten=translation, latency_ms=_ms(t1))
                async with deps.pool.connection() as conn:
                    retrieved = await retrieve(
                        conn,
                        build=build,
                        query=query,
                        config=config.retrieval,
                        embedder=deps.query_embedder,
                        lexical=deps.lexical,
                    )
                    ranked = await chunks_repo.load_context(conn, retrieved.hits)
    reading: _Reading | None = None
    if chat_rules and not overview and config.retrieval.retriever == "vector" and ranked:
        reading = await _choose_what_to_read(deps, config, build, query, retrieved)
        if reading is not None:
            ranked = reading.ranked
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
            name_files=several_files,
            translation=translation,
        )
    except ContextOverflow as exc:
        raise ContextWindowExceeded(str(exc)) from exc
    if len(fitted) < len(kept):  # the context window, not the history cap, dropped more turns
        kept = fitted
        dropped = len(shown) - len(kept)
        left = {t.id for t in kept}
        dropped_ids = tuple(str(t.id) for t in shown if t.id is not None and t.id not in left)
    messages = render_prompt(
        kept,
        selected,
        question,
        overview=overview,
        sample=partial,
        chapter=chapter_title,
        name_files=several_files,
        translation=translation,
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
            reasons=()
            if reading is None
            else tuple(reading.why.get(c.chunk_id, "meaning") for c in selected),
            places=() if reading is None else tuple(reading.places[c.chunk_id] for c in selected),
            passages=0 if reading is None else len(reading.places),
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

    # Only a chat answer from plain search can look further; an overview has read its document.
    can_look_further = chat_rules and not overview and config.retrieval.retriever == "vector"
    first: Answered | None = None
    # aclosing: a cancelled answer must close the provider's stream now, not when it is collected.
    async with aclosing(
        _generate(
            deps,
            config,
            prepared,
            max_output=max_output,
            seed=seed,
            partial=partial,
            hold_refusal=can_look_further,
            stop_loops=chat_rules,
        )
    ) as events:
        async for event in events:
            if isinstance(event, Answered) and can_look_further and is_abstention(event.text):
                first = event
            else:
                yield event
    if first is None:
        return

    # ADR-0062: the refusal was held back, so nothing has been shown yet.
    if general:  # the files have the word but not the answer, as the router expected
        begun = False
        try:
            async with aclosing(
                _answer_generally(
                    deps, config, retrieved, rewrite, rewrite_call, question, query, turns, seed, t0
                )
            ) as pieces:
                async for piece in pieces:
                    begun = begun or not isinstance(piece, Prepared)
                    yield _with_first_call(piece, first) if isinstance(piece, Answered) else piece
        except LLMError:
            if begun:
                raise
            logger.warning("general answer failed; keeping the refusal", exc_info=True)
            yield prepared
            yield TextDelta(text=first.text)
            yield first
        return
    wider = await _look_further(
        deps, config, build, prepared, retrieved, question, kept,
        several_files=several_files, translation=translation,
    )  # fmt: skip
    if wider is None:
        yield TextDelta(text=first.text)
        yield first
        return
    yield wider
    begun = False
    try:
        async with aclosing(
            _generate(
                deps,
                config,
                wider,
                max_output=max_output,
                seed=seed,
                partial=False,
                hold_refusal=False,
                stop_loops=chat_rules,
            )
        ) as events:
            async for event in events:
                begun = True
                yield _with_first_call(event, first) if isinstance(event, Answered) else event
    except LLMError:
        if begun:
            raise
        # The first look did answer: it found nothing. Better that than an error.
        logger.warning("second look failed; keeping the refusal", exc_info=True)
        yield prepared
        yield TextDelta(text=first.text)
        yield first


def _with_first_call(answered: Answered, first: Answered) -> Answered:
    """Count the tokens and cost of both model calls."""
    usage = answered.usage
    if usage is not None and first.usage is not None:
        usage = Usage(
            prompt_tokens=usage.prompt_tokens + first.usage.prompt_tokens,
            completion_tokens=usage.completion_tokens + first.usage.completion_tokens,
        )
    cost = answered.cost_usd
    if cost is not None and first.cost_usd is not None:
        cost += first.cost_usd
    return replace(answered, usage=usage, cost_usd=cost)


async def _is_general(
    deps: EngineDeps,
    config: ChatConfig,
    query: str,
    retrieved: Retrieved,
    filenames: Sequence[str],
    *,
    bare: bool,
) -> bool:
    """Whether the message has nothing to do with the files. A good match is never put in doubt,
    and any failure means the files are searched."""
    if deps.general_below is None or retrieved.vector is None:
        return False
    if not 0 < len(filenames) <= MAX_TITLES:  # it cannot judge files it is not told about
        return False
    if max((h.score for h in retrieved.vector.hits), default=0.0) >= deps.general_below:
        return False
    try:
        async with asyncio.timeout(ROUTE_TIMEOUT_S):
            done = await deps.llm.complete(
                list(build_route_prompt(query, filenames, bare=bare)),
                config.model,
                temperature=0.0,
                max_tokens=16,  # one word; some hosted models return nothing under 8
            )
    except Exception:  # anything provider-side
        logger.warning("routing failed; searching the files", exc_info=True)
        return False
    return is_general(done.text)


async def _mostly_missing(deps: EngineDeps, build: IndexBuild, query: str) -> bool:
    try:
        async with deps.pool.connection() as conn:
            index = await deps.lexical.get(conn, build.id, "none")
        return await asyncio.to_thread(index.mostly_lacks, query)
    except Exception:
        logger.warning("word check failed; searching the files", exc_info=True)
        return False


async def _answer_generally(
    deps: EngineDeps,
    config: ChatConfig,
    retrieved: Retrieved,
    rewrite: RewriteStage | None,
    rewrite_call: RewriteCall | None,
    question: str,
    query: str,
    history: list[Turn],
    seed: int,
    started: float,
) -> AsyncGenerator[EngineEvent, None]:
    """No passages reach the model or the page: the trace keeps only what was looked at."""
    messages = build_general_prompt(question, history[-GENERAL_HISTORY:])
    prepared = Prepared(
        vector=retrieved.vector,
        bm25=retrieved.bm25,
        fused=retrieved.fused,
        rewrite=rewrite,
        rewrite_call=rewrite_call,
        rerank=None,
        retrieval_ms=_ms(started),
        context=ContextStage(
            chunks=(),
            history_turns=len(messages) - 2,
            dropped_turns=len(history) - (len(messages) - 2),
            tokens=0,
        ),
        chunks=(),
        candidates=(),
        query=query,
        prompt_hash=prompt_hash(config.model, messages),
        model=config.model,
        messages=messages,
        general=True,
    )
    yield prepared
    async with aclosing(
        _generate(
            deps,
            config,
            prepared,
            max_output=config.max_output_tokens,
            seed=seed,
            partial=False,
            hold_refusal=False,
            stop_loops=True,
        )
    ) as events:
        async for event in events:
            if isinstance(event, Answered):
                # Always said, even of a cut-off answer: it did not come from the files.
                generate = replace(event.generate, finish_reason=GENERAL)
                yield replace(event, finish_reason=GENERAL, generate=generate)
            else:
                yield event


async def _translate(
    deps: EngineDeps, config: ChatConfig, query: str, passages: Sequence[ContextChunk]
) -> str | None:
    """``query`` in the language of the passages found, when that is another language. None when it
    is the same, or the model fails: the original words are then used."""
    asked = "banglish" if is_banglish(query) else text_language(query)
    found = text_language("\n".join(c.text for c in passages))
    target = {"en": "English", "bn": "Bangla"}.get(found)
    if target is None or found == asked:
        return None
    try:
        async with asyncio.timeout(TRANSLATE_TIMEOUT_S):
            done = await deps.llm.complete(
                list(build_translation_prompt(query, target)),
                config.model,
                temperature=0.0,
                max_tokens=120,
            )
    except Exception:  # anything provider-side: a refusal or the original words still work
        logger.warning("question translation failed; searching with the original", exc_info=True)
        return None
    if "\x00" in done.text:  # a trace cannot store it
        return None
    translated, fell_back = parse_rewrite(done.text, query)
    return None if fell_back else translated


async def _look_further(
    deps: EngineDeps,
    config: ChatConfig,
    build: IndexBuild,
    before: Prepared,
    retrieved: Retrieved,
    question: str,
    history: list[Turn],
    *,
    several_files: bool,
    translation: str | None,
) -> Prepared | None:
    """The next passages the model has not seen, by meaning and by shared words together. None when
    there are no others."""
    t0 = time.perf_counter()
    # Latin-letter Bangla was tried before the first look: a second wait would not help.
    query = (
        None
        if is_banglish(before.query)
        else await _translate(deps, config, before.query, before.chunks)
    )
    translation = query or translation
    translate_ms = _ms(t0)
    words = replace(
        config.retrieval, retriever="bm25", bm25_k1=1.2, bm25_b=0.75, bm25_stopwords="none"
    )
    async with deps.pool.connection() as conn:
        by_words = await retrieve(
            conn,
            build=build,
            query=query or before.query,
            config=words,
            embedder=deps.query_embedder,
            lexical=deps.lexical,
        )
        vector = before.vector
        rankings = [retrieved.hits, by_words.hits]
        if query is not None:
            translated = await retrieve(
                conn,
                build=build,
                query=query,
                config=config.retrieval,
                embedder=deps.query_embedder,
                lexical=deps.lexical,
            )
            # The first search did not help; the translated one leads.
            rankings = [translated.hits, by_words.hits]
            vector = translated.vector
        hits = rrf(rankings, limit=2 * config.retrieval.k)
        ranked = await chunks_repo.load_context(conn, hits)
    seen = {c.chunk_id for c in before.chunks}
    unseen = [c for c in ranked if c.chunk_id not in seen]
    budget = int(config.budget_tokens * SECOND_LOOK_FACTOR)
    chosen = tuple(
        replace(c, marker=f"c{n}")
        for n, c in enumerate(select_within_budget(unseen, budget), start=1)
    )
    if not chosen:
        return None
    try:
        kept = fit_history(
            history,
            chosen,
            question,
            num_ctx=deps.num_ctx,
            reserve=max(GENERATION_RESERVE_TOKENS, config.max_output_tokens),
            name_files=several_files,
            translation=translation,
        )
    except ContextOverflow:
        return None
    messages = render_prompt(
        kept, chosen, question, name_files=several_files, translation=translation
    )
    fused = RankingStage(
        hits=tuple(TraceHit(chunk=h.chunk_id, rank=h.rank, score=h.score) for h in hits),
        ms=_ms(t0),
    )
    return replace(
        before,
        vector=vector,
        bm25=by_words.bm25,
        fused=fused,
        rerank=None,
        retrieval_ms=before.retrieval_ms + _ms(t0),
        context=replace(
            before.context,
            chunks=tuple(c.chunk_id for c in chosen),
            tokens=sum(c.token_count for c in chosen),
            reasons=("second_look",) * len(chosen),
            places=(),
            passages=0,
            history_turns=len(kept),
            dropped_turns=before.context.dropped_turns + len(history) - len(kept),
            dropped_message_ids=(
                *before.context.dropped_message_ids,
                *(str(t.id) for t in history[: len(history) - len(kept)] if t.id is not None),
            ),
        ),
        chunks=chosen,
        candidates=tuple(ranked),
        query=query or before.query,
        rewrite=before.rewrite
        if query is None
        else RewriteStage(original=question, rewritten=query, latency_ms=translate_ms),
        prompt_hash=prompt_hash(config.model, messages),
        messages=messages,
    )


async def _generate(
    deps: EngineDeps,
    config: ChatConfig,
    prepared: Prepared,
    *,
    max_output: int,
    seed: int,
    partial: bool,
    hold_refusal: bool,
    stop_loops: bool,
) -> AsyncGenerator[TextDelta | Answered, None]:
    """One model call. ``hold_refusal``: text is held back for as long as it could still be the
    refusal phrase; a refusal is then only in ``Answered``."""
    started = time.perf_counter()
    first_token_ms: float | None = None
    text = ""
    sent = 0 if hold_refusal else -1  # -1: nothing is held back
    final = None
    model = config.model
    sent_seed: int | None = seed
    looping = False
    stream = deps.llm.stream(
        list(prepared.messages),
        config.model,
        temperature=config.temperature,
        max_tokens=max_output,
        seed=seed,
    )
    try:
        async for delta in stream:
            model = delta.model or model
            sent_seed = None if delta.unseeded else seed
            if delta.text:
                if first_token_ms is None:
                    first_token_ms = _ms(started)
                text += delta.text
                if sent < 0:
                    yield TextDelta(text=delta.text)
                elif not could_be_abstention(text):
                    sent = -1
                    yield TextDelta(text=text)
                if stop_loops and is_looping(text):
                    looping = True
                    break
            if delta.finish_reason is not None:
                final = delta
    finally:
        await stream.aclose()
    if not looping and (final is None or final.finish_reason is None):
        raise EngineError("LLM stream ended without a finish reason")
    if sent >= 0 and text and not is_abstention(text):  # only the start of the phrase
        yield TextDelta(text=text)
    # A cut-off answer stays "length": that matters more than what was read.
    finish_reason = "length" if looping else (final and final.finish_reason) or "stop"
    if partial and finish_reason != "length":
        finish_reason = OVERVIEW_PARTIAL
    if stop_loops and finish_reason == "stop" and not is_abstention(text):  # chat only
        marker = forgotten_citation(text, prepared.chunks)
        if marker is not None:
            text += f" [{marker}]"
            yield TextDelta(text=f" [{marker}]")
    yield Answered(
        text=text,
        finish_reason=finish_reason,
        usage=None if final is None else final.usage,
        cost_usd=None if final is None else final.cost_usd,
        cache_hit=final is not None and final.cache_hit,
        generate=GenerateStage(
            model=model,
            finish_reason=finish_reason,
            output_chars=len(text),
            first_token_ms=first_token_ms,
            total_ms=_ms(started),
            seed=sent_seed,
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
