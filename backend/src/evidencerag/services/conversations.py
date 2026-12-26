"""Conversations, sends and the generation task body (ADR-0030..0032).

A turn is three transactions: T1 (send, one commit, then the task starts), T2 (short read
connections inside the engine), T3 (one terminal transaction). No pool connection is held
while the LLM streams.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg.errors

from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import conversations as repo
from evidencerag.adapters.storage import generations as gen_repo
from evidencerag.adapters.storage import index_builds as builds_repo
from evidencerag.adapters.storage import messages as messages_repo
from evidencerag.adapters.storage import traces as traces_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.app_help import match_app_help
from evidencerag.core.claims import parse_citations, resolve, verification_sentences
from evidencerag.core.embedding import EmbeddingServiceError
from evidencerag.core.events import (
    GenerationCancelled,
    GenerationFailed,
    GenerationStarted,
    MessageCompleted,
    MessageDelta,
    RetrievalCompleted,
    VerificationCompleted,
)
from evidencerag.core.general import GENERAL
from evidencerag.core.llm import LLMError
from evidencerag.core.small_talk import SMALL_TALK, match_small_talk
from evidencerag.core.verification import apply_verdicts, verdict_json
from evidencerag.domain.answer import LLM_SEED, attempt_seed
from evidencerag.domain.conversation import (
    Citation,
    Conversation,
    Generation,
    GenerationStatus,
    Message,
)
from evidencerag.domain.index_build import IndexBuild
from evidencerag.domain.pipeline import ChatConfig
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.trace import GenerateStage, VerifyStage
from evidencerag.domain.verification import LlmCallRecord, Verdict
from evidencerag.domain.visitor import Visitor
from evidencerag.services.config import ChatSetup, load_chat_config
from evidencerag.services.document_requests import read_request
from evidencerag.services.engine import (
    Answered,
    EngineDeps,
    OverviewOf,
    Prepared,
    TextDelta,
    answer_question,
    build_trace,
)
from evidencerag.services.errors import (
    CollectionNotFound,
    CollectionNotIndexed,
    Conflict,
    ContextWindowExceeded,
    ConversationNotFound,
    GenerationInProgress,
    IdempotencyKeyReused,
    IndexIncompatible,
    InvalidInput,
    MessageNotFound,
    VerifierUnavailable,
)
from evidencerag.services.generations import (
    FAILURE_MESSAGES,
    GenerationRegistry,
    LiveGeneration,
    Slot,
    failure_info,
    generation_slot,
)
from evidencerag.services.quota import Meter
from evidencerag.services.verify import (
    UNSUPPORTED_LANGUAGE,
    VerifyResult,
    to_llm_call,
    verify_answer,
)
from evidencerag.settings import Settings

logger = logging.getLogger(__name__)

TITLE_CHARS = 80
ONE_STREAMING = "uq_generations_one_streaming"


# --- conversations -------------------------------------------------------------------------


def _check_text(name: str, value: str) -> None:
    if "\x00" in value:
        raise InvalidInput(f"Invalid request: {name} (contains_nul)")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidInput(f"Invalid request: {name} (invalid_unicode)") from None


async def create_conversation(
    pool: Pool,
    *,
    visitor: Visitor | None,
    collection_id: UUID,
    pipeline_config_id: UUID | None,
    setup: ChatSetup,
    title: str | None,
    meter: Meter | None = None,
) -> Conversation:
    default_config_id = await setup.ensure()
    if title is not None:
        _check_text("title", title)
    async with pool.connection() as conn, conn.transaction():
        if not await collections_repo.exists(conn, collection_id, lock=True):
            raise CollectionNotFound(f"Collection {collection_id} not found")
        config_id = pipeline_config_id or default_config_id
        await load_chat_config(conn, config_id)  # 404 / 422 when unusable
        conversation = await repo.insert(
            conn,
            owner=None if visitor is None else visitor.owner,
            collection_id=collection_id,
            pipeline_config_id=config_id,
            title=title,
        )
        if meter is not None:
            await meter.charge(conn, "items")
        return conversation


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationPage:
    items: list[Conversation]
    next_after: tuple[datetime, UUID] | None


async def list_conversations(
    pool: Pool,
    *,
    visitor: Visitor | None,
    after: tuple[datetime, UUID] | None,
    limit: int,
    collection_id: UUID | None = None,
    q: str | None = None,
) -> ConversationPage:
    """``q``: keep the chats matching all its whitespace-separated terms (ADR-0049 §6)."""
    patterns = None if q is None else repo.like_patterns(q.split())
    async with pool.connection() as conn:
        rows = await repo.list_page(
            conn,
            owner=None if visitor is None else visitor.owner,
            after=after,
            limit=limit + 1,
            collection_id=collection_id,
            patterns=patterns,
        )
    if len(rows) > limit:
        items = rows[:limit]
        last = items[-1]
        return ConversationPage(items=items, next_after=(last.last_activity_at, last.id))
    return ConversationPage(items=rows, next_after=None)


async def get_conversation(pool: Pool, conversation_id: UUID) -> Conversation:
    async with pool.connection() as conn:
        conversation = await repo.get(conn, conversation_id)
    if conversation is None:
        raise ConversationNotFound(f"Conversation {conversation_id} not found")
    return conversation


async def rename_conversation(pool: Pool, conversation_id: UUID, title: str) -> Conversation:
    _check_text("title", title)
    async with pool.connection() as conn, conn.transaction():
        conversation = await repo.rename(conn, conversation_id, title)
    if conversation is None:
        raise ConversationNotFound(f"Conversation {conversation_id} not found")
    return conversation


async def delete_conversation(
    pool: Pool, registry: GenerationRegistry, conversation_id: UUID
) -> None:
    """Soft delete (ADR-0049). A running answer is told to stop; its task then ends through the
    normal path and still stores its trace. Returns without waiting for it."""
    async with pool.connection() as conn, conn.transaction():
        if not await repo.soft_delete(conn, conversation_id):
            raise ConversationNotFound(f"Conversation {conversation_id} not found")
        running = await gen_repo.streaming_id(conn, conversation_id)
    if running is not None:
        registry.request_cancel(running)


async def remove_collection(pool: Pool, registry: GenerationRegistry, collection_id: UUID) -> None:
    """Hide a collection with its documents and chats (ADR-0056). Rows, runs and traces are kept.
    Running answers are told to stop, as in ``delete_conversation``."""
    async with pool.connection() as conn, conn.transaction():
        if not await collections_repo.soft_delete(conn, collection_id):
            raise CollectionNotFound(f"Collection {collection_id} not found")
        running = await repo.soft_delete_in_collection(conn, collection_id)
    for generation_id in running:
        registry.request_cancel(generation_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class MessagePage:
    items: list[Message]
    next_before_seq: int | None


async def list_messages(
    pool: Pool, conversation_id: UUID, *, before_seq: int | None, limit: int
) -> MessagePage:
    async with pool.connection() as conn:
        if await repo.get(conn, conversation_id) is None:
            raise ConversationNotFound(f"Conversation {conversation_id} not found")
        rows = await messages_repo.page_before(
            conn, conversation_id, before_seq=before_seq, limit=limit + 1
        )
    if len(rows) > limit:
        rows = rows[1:]
        return MessagePage(items=rows, next_before_seq=rows[0].seq)
    return MessagePage(items=rows, next_before_seq=None)


# --- send (T1) -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class SendResult:
    user_message: Message
    assistant_message_id: UUID
    generation_id: UUID
    replayed: bool


def validate_content(content: str, max_chars: int) -> None:
    if not content.strip():
        raise InvalidInput("Invalid request: content (empty)")
    if len(content) > max_chars:
        raise InvalidInput(f"Invalid request: content (longer than {max_chars} characters)")
    _check_text("content", content)


async def send_message(
    pool: Pool,
    registry: GenerationRegistry,
    deps: EngineDeps,
    settings: Settings,
    setup: ChatSetup,
    conversation_id: UUID,
    content: str,
    idempotency_key: str | None,
    *,
    meter: Meter | None = None,
) -> SendResult:
    """Cap-checked send: 503 ``busy`` over ``max_concurrent_generations``."""
    with generation_slot(registry, settings.max_concurrent_generations) as slot:
        return await _send_message(
            pool,
            registry,
            deps,
            settings,
            setup,
            conversation_id,
            content,
            idempotency_key,
            slot,
            meter,
        )


async def _send_message(
    pool: Pool,
    registry: GenerationRegistry,
    deps: EngineDeps,
    settings: Settings,
    setup: ChatSetup,
    conversation_id: UUID,
    content: str,
    idempotency_key: str | None,
    slot: Slot,
    meter: Meter | None,
) -> SendResult:
    """T1: one transaction; the task starts only after it commits."""
    await setup.ensure()  # the startup sweep must have run before any generation starts
    validate_content(content, settings.max_question_chars)
    if idempotency_key is not None:
        _check_text("Idempotency-Key", idempotency_key)
    try:
        async with pool.connection() as conn, conn.transaction():
            conversation = await repo.lock(conn, conversation_id)
            if conversation is None:
                raise ConversationNotFound(f"Conversation {conversation_id} not found")
            if idempotency_key is not None:
                prior = await messages_repo.by_idempotency_key(
                    conn, conversation_id, idempotency_key
                )
                if prior is not None:
                    if prior.user_message.content != content or prior.generation_id is None:
                        raise IdempotencyKeyReused("Idempotency-Key was used with other content")
                    return SendResult(
                        user_message=prior.user_message,
                        assistant_message_id=prior.assistant_message_id,
                        generation_id=prior.generation_id,
                        replayed=True,
                    )
            build = await builds_repo.get_active(conn, conversation.collection_id)
            if build is None:
                raise CollectionNotIndexed("The collection has no active index build")
            # Holding the conversation lock, past the replay check: only now take a global slot,
            # so concurrent sends that end in 409 or a replay never count against the cap.
            slot.reserve()
            embedder = deps.query_embedder
            if (build.embed_model, build.embed_revision) != (embedder.model_id, embedder.revision):
                raise IndexIncompatible("The active index was built with a different embedder")
            config = await load_chat_config(conn, conversation.pipeline_config_id)
            seq = await messages_repo.next_seq(conn, conversation_id)
            user = await messages_repo.insert_user(
                conn,
                conversation_id=conversation_id,
                seq=seq,
                content=content,
                idempotency_key=idempotency_key,
            )
            assistant_id = await messages_repo.insert_assistant(
                conn, conversation_id=conversation_id, seq=seq + 1
            )
            generation_id = await gen_repo.insert_streaming(
                conn, message_id=assistant_id, conversation_id=conversation_id, build_id=build.id
            )
            await messages_repo.set_active_generation(conn, assistant_id, generation_id)
            # Small talk does not title a chat (ADR-0050 §9); the first real question does.
            title = None if match_small_talk(content) else " ".join(content.split())[:TITLE_CHARS]
            await repo.touch(conn, conversation_id, title=title)
            if meter is not None:  # last in the transaction; a refusal rolls all of it back
                await meter.charge(conn, "questions")
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name == ONE_STREAMING:
            raise GenerationInProgress(
                "This conversation already has a generation running"
            ) from exc
        raise

    registry.start(
        generation_id,
        lambda live: run_generation(
            live,
            pool=pool,
            deps=deps,
            settings=settings,
            generation_id=generation_id,
            message_id=assistant_id,
            conversation_id=conversation_id,
            user_seq=seq,
            build=build,
            config=config,
            question=content,
        ),
    )
    slot.started()
    return SendResult(
        user_message=user,
        assistant_message_id=assistant_id,
        generation_id=generation_id,
        replayed=False,
    )


# --- regenerate (CHAT-6) -------------------------------------------------------------------


async def list_generations(pool: Pool, message_id: UUID) -> list[tuple[Generation, list[Citation]]]:
    """Every generation of an assistant message, newest first, each with its citations."""
    async with pool.connection() as conn:
        if await messages_repo.assistant_turn(conn, message_id) is None:
            raise MessageNotFound(f"Message {message_id} not found")
        gens = await gen_repo.list_for_message(conn, message_id)
        return [
            (g, await gen_repo.list_citations(conn, g.id))
            if g.status is GenerationStatus.COMPLETED
            else (g, [])
            for g in gens
        ]


async def regenerate_message(
    pool: Pool,
    registry: GenerationRegistry,
    deps: EngineDeps,
    settings: Settings,
    setup: ChatSetup,
    assistant_message_id: UUID,
    idempotency_key: str | None,
    *,
    meter: Meter | None = None,
) -> SendResult:
    """T1 for a regenerate: a new generation on the same assistant message.

    The shown generation (``active_generation_id``) switches only when the new one completes.
    Counts against ``max_concurrent_generations`` like a send (503 ``busy``).
    """
    with generation_slot(registry, settings.max_concurrent_generations) as slot:
        return await _regenerate_message(
            pool,
            registry,
            deps,
            settings,
            setup,
            assistant_message_id,
            idempotency_key,
            slot,
            meter,
        )


async def _regenerate_message(
    pool: Pool,
    registry: GenerationRegistry,
    deps: EngineDeps,
    settings: Settings,
    setup: ChatSetup,
    assistant_message_id: UUID,
    idempotency_key: str | None,
    slot: Slot,
    meter: Meter | None,
) -> SendResult:
    await setup.ensure()
    if idempotency_key is not None:
        _check_text("Idempotency-Key", idempotency_key)
    try:
        async with pool.connection() as conn, conn.transaction():
            conversation_id = await messages_repo.conversation_of(conn, assistant_message_id)
            if conversation_id is None:
                raise MessageNotFound(f"Message {assistant_message_id} not found")
            conversation = await repo.lock(conn, conversation_id)
            if conversation is None:
                raise ConversationNotFound(f"Conversation {conversation_id} not found")
            turn = await messages_repo.assistant_turn(conn, assistant_message_id)
            if turn is None:
                raise MessageNotFound(f"Message {assistant_message_id} not found")
            user = await messages_repo.user_message_before(conn, conversation_id, turn.seq)
            if user is None or user.content is None:
                raise MessageNotFound(f"Message {assistant_message_id} has no question")
            if idempotency_key is not None:
                prior = await gen_repo.by_idempotency_key(
                    conn, assistant_message_id, idempotency_key
                )
                if prior is not None:
                    return SendResult(
                        user_message=user,
                        assistant_message_id=turn.id,
                        generation_id=prior,
                        replayed=True,
                    )
            if not turn.is_last:
                raise Conflict("Only the last answer can be regenerated")
            build = await builds_repo.get_active(conn, conversation.collection_id)
            if build is None:
                raise CollectionNotIndexed("The collection has no active index build")
            embedder = deps.query_embedder
            if (build.embed_model, build.embed_revision) != (embedder.model_id, embedder.revision):
                raise IndexIncompatible("The active index was built with a different embedder")
            # As in send: take the global slot only past the lock, the replay check and the
            # last-answer check, so requests that end in 409 or a replay never hold one.
            slot.reserve()
            config = await load_chat_config(conn, conversation.pipeline_config_id)
            # The conversation row is locked, so the count is race-free: the first answer used
            # attempt 0, this regenerate gets the next seed (recorded in the trace).
            seed = attempt_seed(len(await gen_repo.list_for_message(conn, turn.id)))
            generation_id = await gen_repo.insert_streaming(
                conn,
                message_id=turn.id,
                conversation_id=conversation_id,
                build_id=build.id,
                idempotency_key=idempotency_key,
            )
            await repo.touch(conn, conversation_id)
            if meter is not None:
                await meter.charge(conn, "questions")
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name == ONE_STREAMING:
            raise GenerationInProgress(
                "This conversation already has a generation running"
            ) from exc
        raise

    question = user.content
    registry.start(
        generation_id,
        lambda live: run_generation(
            live,
            pool=pool,
            deps=deps,
            settings=settings,
            generation_id=generation_id,
            message_id=turn.id,
            conversation_id=conversation_id,
            user_seq=user.seq,
            build=build,
            config=config,
            question=question,
            seed=seed,
        ),
    )
    slot.started()
    return SendResult(
        user_message=user,
        assistant_message_id=turn.id,
        generation_id=generation_id,
        replayed=False,
    )


# --- the task body -------------------------------------------------------------------------


@dataclass(slots=True)
class _Progress:
    prepared: Prepared | None = None
    answered: Answered | None = None
    parts: list[str] | None = None
    llm_started: float | None = None
    first_token_ms: float | None = None
    seed: int = LLM_SEED

    @property
    def text(self) -> str:
        return "".join(self.parts or [])


@dataclass(frozen=True, slots=True, kw_only=True)
class _Outcome:
    status: GenerationStatus
    error: str | None = None
    message: str = ""
    retryable: bool = False


def chunk_payloads(chunks: tuple[ContextChunk, ...]) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "marker": c.marker,
            "chunk_id": str(c.chunk_id),
            "document_id": str(c.document_id),
            "filename": c.filename,
            "heading_path": list(c.heading_path),
            "start_char": c.start,
            "end_char": c.end,
            "score": c.score,
        }
        for c in chunks
    )


PREVIEW_CHARS = 160


def candidate_payloads(prepared: Prepared) -> tuple[dict[str, Any], ...]:
    """Every ranked passage; ``marker`` is set on the ones given to the model (ADR-0057)."""
    markers = {c.chunk_id: c.marker for c in prepared.chunks}
    return tuple(
        {
            "rank": i + 1,
            "chunk_id": str(c.chunk_id),
            "document_id": str(c.document_id),
            "filename": c.filename,
            "heading_path": list(c.heading_path),
            "score": c.score,
            "token_count": c.token_count,
            "preview": c.text[:PREVIEW_CHARS],
            "marker": markers.get(c.chunk_id),
        }
        for i, c in enumerate(prepared.candidates)
    )


def rewrite_payload(prepared: Prepared) -> dict[str, Any] | None:
    r = prepared.rewrite
    if r is None:
        return None
    return {
        "original": r.original,
        "rewritten": r.rewritten,
        "ms": r.latency_ms,
        "skipped": r.skipped,
        "fallback": r.fallback,
    }


def _failure(code: str) -> _Outcome:
    code, message, retryable = failure_info(code)
    return _Outcome(
        status=GenerationStatus.FAILED, error=code, message=message, retryable=retryable
    )


async def run_generation(
    live: LiveGeneration,
    *,
    pool: Pool,
    deps: EngineDeps,
    settings: Settings,
    generation_id: UUID,
    message_id: UUID,
    conversation_id: UUID,
    user_seq: int,
    build: IndexBuild,
    config: ChatConfig,
    question: str,
    seed: int = LLM_SEED,
) -> None:
    """Drive the engine, stream events, then run T3 exactly once (ADR-0031)."""
    progress = _Progress(parts=[], seed=seed)
    live.emit(GenerationStarted(generation_id=str(generation_id), message_id=str(message_id)))
    outcome: _Outcome
    # No deadline during embedding/retrieval (a cold embedder load is not an LLM timeout); it is
    # armed when Prepared arrives and so covers only the LLM stream.
    deadline = asyncio.timeout(None)
    try:
        if live.cancel_requested:  # Stop/shutdown arrived before the first step
            raise asyncio.CancelledError
        talk = match_small_talk(question)
        fixed = (
            match_app_help(question, general=bool(deps.general_below))
            if talk is None
            else talk.reply
        )
        about: OverviewOf | None = None
        if fixed is None:
            async with pool.connection() as conn:
                history = await messages_repo.history(
                    conn, conversation_id, before_seq=user_seq, limit=config.history_max_turns
                )
                documents = await chunks_repo.documents_of_build(conn, build.id)
            request = await read_request(pool, question, documents)
            if isinstance(request, str):
                fixed = request
            else:
                about = request
        if fixed is not None:  # ADR-0050: no history, rewrite, retrieval or model call
            _reply_fixed(live, progress, fixed)
        else:
            async with deadline:
                events = answer_question(
                    deps,
                    origin="chat",
                    config=config,
                    build=build,
                    question=question,
                    history=history,
                    seed=seed,
                    overview_of=about,
                    chat_rules=True,
                    several_files=len(documents) > 1,
                    # A regenerated answer always comes from the files, in case the route was wrong.
                    filenames=[name for _, name in documents] if seed == LLM_SEED else (),
                )
                try:
                    async for ev in events:
                        if isinstance(ev, Prepared):
                            progress.prepared = ev
                            progress.llm_started = time.perf_counter()
                            deadline.reschedule(
                                asyncio.get_running_loop().time() + settings.llm_total_timeout_s
                            )
                            live.emit(
                                RetrievalCompleted(
                                    ms=ev.retrieval_ms,
                                    chunks=chunk_payloads(ev.chunks),
                                    build_id=str(build.id),
                                    query=ev.query,
                                    rewrite=rewrite_payload(ev),
                                    candidates=candidate_payloads(ev),
                                    general=ev.general,
                                )
                            )
                        elif isinstance(ev, TextDelta):
                            assert progress.parts is not None
                            if progress.first_token_ms is None and progress.llm_started is not None:
                                progress.first_token_ms = (
                                    time.perf_counter() - progress.llm_started
                                ) * 1000.0
                            progress.parts.append(ev.text)
                            live.emit(MessageDelta(text=ev.text))
                        else:
                            progress.answered = ev
                            live.phase = "finishing"  # synchronous: Stop is now a no-op
                finally:
                    await events.aclose()
        if progress.answered is None:
            raise RuntimeError("engine ended without Answered")
        outcome = _Outcome(status=GenerationStatus.COMPLETED)
    except asyncio.CancelledError:
        live.phase = "finishing"
        interrupted = live.interrupt
        outcome = (
            _failure("interrupted") if interrupted else _Outcome(status=GenerationStatus.CANCELLED)
        )
        fin = asyncio.ensure_future(
            _finalize(pool, live, deps, config, build, question, generation_id, conversation_id,
                      progress, outcome)
        )  # fmt: skip
        # shield: a second cancel (e.g. shutdown after Stop) interrupts this await but not T3
        # itself. The finally still emits the terminal event if T3 finished by then; the
        # re-raise below keeps the task cancelled.
        try:
            await asyncio.shield(fin)
        finally:
            if fin.done() and not fin.cancelled() and fin.exception() is None:
                _emit_terminal(live, fin.result(), progress)
        raise
    except TimeoutError:
        if not deadline.expired():
            logger.exception("generation failed", extra={"generation_id": str(generation_id)})
            outcome = _failure("internal_error")
        else:
            outcome = _failure("llm_timeout")
    except LLMError as exc:
        outcome = _failure(exc.code if exc.code in FAILURE_MESSAGES else "llm_error")
    except EmbeddingServiceError as exc:
        logger.warning("%s", exc, extra={"generation_id": str(generation_id)})
        outcome = _failure("search_unavailable")
    except ContextWindowExceeded as exc:
        logger.warning("%s", exc, extra={"generation_id": str(generation_id)})
        outcome = _failure(exc.code)
    except Exception:
        logger.exception("generation failed", extra={"generation_id": str(generation_id)})
        outcome = _failure("internal_error")
    live.phase = "finishing"
    final = await _finalize(
        pool, live, deps, config, build, question, generation_id, conversation_id, progress, outcome
    )
    _emit_terminal(live, final, progress)


def _reply_fixed(live: LiveGeneration, progress: _Progress, text: str) -> None:
    """A small-talk answer: one delta, then the usual terminal transaction. ``prepared`` stays
    None, so there are no citations, no verifier run and no ``llm_calls`` row."""
    assert progress.parts is not None
    progress.parts.append(text)
    live.emit(MessageDelta(text=text))
    progress.answered = Answered(
        text=text,
        finish_reason=SMALL_TALK,
        usage=None,
        cost_usd=0.0,
        generate=GenerateStage(
            model="none",
            finish_reason=SMALL_TALK,
            output_chars=len(text),
            first_token_ms=None,
            total_ms=0.0,
        ),
    )
    live.phase = "finishing"  # synchronous: Stop is now a no-op


def _emit_terminal(live: LiveGeneration, final: "_Final", progress: _Progress) -> None:
    """Append the terminal event(s) after the commit (ADR-0031 §4)."""
    live.final_status = final.outcome.status
    text = final.text
    if final.outcome.status is GenerationStatus.COMPLETED:
        answered = progress.answered
        assert answered is not None
        usage = answered.usage
        live.emit(
            MessageCompleted(
                finish_reason=answered.finish_reason,
                input_tokens=None if usage is None else usage.prompt_tokens,
                output_tokens=None if usage is None else usage.completion_tokens,
                cost_usd=answered.cost_usd,
                text_length=len(text),
            )
        )
        live.emit(
            VerificationCompleted(
                sentences=verification_sentences(text, final.citations, final.verdicts),
                verifier=final.verifier or "none",
                error=final.error,
            )
        )
    elif final.outcome.status is GenerationStatus.CANCELLED:
        live.emit(GenerationCancelled(partial_length=len(text)))
    else:
        assert final.outcome.error is not None
        live.emit(
            GenerationFailed(
                code=final.outcome.error,
                message=final.outcome.message,
                retryable=final.outcome.retryable,
                partial_length=len(text),
            )
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class _Final:
    outcome: _Outcome
    text: str
    citations: tuple[Citation, ...]
    verdicts: tuple[dict[str, Any], ...] | None = None
    verifier: str | None = None
    verifier_error: bool = False
    error: str | None = None  # verification.completed error code, set when verdicts are None


async def _verify(
    deps: EngineDeps, text: str, prepared: Prepared, generation_id: UUID
) -> VerifyResult | None:
    """Run the shared verification path. None: the verifier failed or timed out (never raises
    except to propagate cancellation). A parse error comes back as a result with no verdicts."""
    assert deps.verifier is not None
    try:
        return await verify_answer(
            deps.verifier,
            text,
            prepared.chunks,
            multilingual=deps.multilingual_verifier,
            timeout_s=deps.verify_timeout_s,
            log_extra={"generation_id": str(generation_id)},
        )
    except VerifierUnavailable:
        return None


async def _finalize(
    pool: Pool,
    live: LiveGeneration,
    deps: EngineDeps,
    config: ChatConfig,
    build: IndexBuild,
    question: str,
    generation_id: UUID,
    conversation_id: UUID,
    progress: _Progress,
    outcome: _Outcome,
) -> _Final:
    """T3. Falls back to a minimal ``failed`` transaction if the full one errors."""
    try:
        return await _terminal_transaction(
            pool, live, deps, config, build, question, generation_id, conversation_id,
            progress, outcome,
        )  # fmt: skip
    except _Superseded:
        return _Final(outcome=_failure("interrupted"), text=progress.text, citations=())
    except Exception:
        logger.exception("terminal transaction failed", extra={"generation_id": str(generation_id)})
    failed = _failure("internal_error")
    text = progress.text
    try:
        async with pool.connection() as conn, conn.transaction():
            await gen_repo.finish(
                conn,
                generation_id,
                status=GenerationStatus.FAILED,
                text=text,
                finish_reason="error",
                error=failed.error,
                trace_id=None,
                last_event_seq=live.log.last_seq + 1,
            )
    except Exception:
        logger.exception("fallback transaction failed", extra={"generation_id": str(generation_id)})
    return _Final(outcome=failed, text=text, citations=())


async def _terminal_transaction(
    pool: Pool,
    live: LiveGeneration,
    deps: EngineDeps,
    config: ChatConfig,
    build: IndexBuild,
    question: str,
    generation_id: UUID,
    conversation_id: UUID,
    progress: _Progress,
    outcome: _Outcome,
) -> _Final:
    answered = progress.answered if outcome.status is GenerationStatus.COMPLETED else None
    prepared = progress.prepared
    text = answered.text if answered is not None else progress.text
    if answered is not None:
        generate: GenerateStage | None = answered.generate
        finish_reason = answered.finish_reason
        last_seq = live.log.last_seq + 2  # message.completed, verification.completed
    else:
        finish_reason = "cancelled" if outcome.status is GenerationStatus.CANCELLED else "error"
        last_seq = live.log.last_seq + 1
        generate = None
        if prepared is not None and prepared.general:  # the page must still say so
            finish_reason = GENERAL
        if prepared is not None:
            started = progress.llm_started or time.perf_counter()
            generate = GenerateStage(
                model=config.model,
                finish_reason=finish_reason,
                output_chars=len(text),
                first_token_ms=progress.first_token_ms,
                total_ms=(time.perf_counter() - started) * 1000.0,
                seed=progress.seed,
            )
    verdicts: tuple[Verdict, ...] | None = None
    verify_call: LlmCallRecord | None = None
    verifier_name = None if deps.verifier is None else deps.verifier.name
    verify_stage: VerifyStage | None = None
    verify_error: str | None = None
    if (
        answered is not None
        and prepared is not None
        and deps.verifier is not None
        and prepared.chunks
        and text
    ):
        verified = await _verify(deps, text, prepared, generation_id)
        if verified is not None:
            verdicts, verify_call = verified.verdicts, verified.call
            verify_stage = verified.stage
            verifier_name = verified.stage.verifier
            if verified.error == UNSUPPORTED_LANGUAGE:
                verify_error = UNSUPPORTED_LANGUAGE
        if verdicts is None and verify_error is None:
            verify_error = "verifier_unavailable"
    trace = build_trace(
        origin="chat",
        build=build,
        config=config,
        question=question,
        prepared=prepared,
        generate=generate,
        verify=verify_stage,
    )
    citations: tuple[Citation, ...] = ()
    if text and prepared is not None:
        citations = tuple(resolve(parse_citations(text), prepared.chunks))
    if verdicts is not None:
        citations = apply_verdicts(citations, verdicts)  # ADR-0038 §7: citations hold verdicts
    llm_call = None
    if prepared is not None and generate is not None and generate.finish_reason != "no_context":
        usage = answered.usage if answered is not None else None
        llm_call = gen_repo.LlmCall(
            stage="generate",
            provider=deps.llm_provider,
            model=generate.model,
            prompt_hash=prepared.prompt_hash,
            input_tokens=None if usage is None else usage.prompt_tokens,
            output_tokens=None if usage is None else usage.completion_tokens,
            first_token_ms=generate.first_token_ms,
            ms=generate.total_ms,
            cost_usd=None if answered is None else answered.cost_usd,
        )
    rewrite_call = None if prepared is None else prepared.rewrite_call
    async with pool.connection() as conn, conn.transaction():
        # First, so this locks the conversation before the generation (ADR-0059). A send holds
        # the conversation while it waits for this generation to leave 'streaming'.
        await repo.touch(conn, conversation_id)
        trace_id = await traces_repo.insert_trace(conn, trace)
        if rewrite_call is not None:
            ru = rewrite_call.usage
            await gen_repo.insert_llm_call(
                conn,
                trace_id,
                gen_repo.LlmCall(
                    stage="rewrite",
                    provider=deps.llm_provider,
                    model=rewrite_call.model,
                    prompt_hash=rewrite_call.prompt_hash,
                    input_tokens=None if ru is None else ru.prompt_tokens,
                    output_tokens=None if ru is None else ru.completion_tokens,
                    first_token_ms=None,
                    ms=rewrite_call.ms,
                    cost_usd=rewrite_call.cost_usd,
                ),
            )
        if llm_call is not None:
            await gen_repo.insert_llm_call(conn, trace_id, llm_call)
        if verify_call is not None:
            await gen_repo.insert_llm_call(
                conn, trace_id, to_llm_call(verify_call, deps.llm_provider)
            )
        done = await gen_repo.finish(
            conn,
            generation_id,
            status=outcome.status,
            text=text,
            finish_reason=finish_reason,
            error=outcome.error,
            trace_id=trace_id,
            last_event_seq=last_seq,
        )
        if not done:
            raise _Superseded
        await gen_repo.insert_citations(conn, generation_id, citations)
        if outcome.status is GenerationStatus.COMPLETED:
            await messages_repo.activate_generation(conn, generation_id)
    return _Final(
        outcome=outcome,
        text=text,
        citations=citations,
        verdicts=None if verdicts is None else tuple(verdict_json(v) for v in verdicts),
        verifier=verifier_name,
        verifier_error=verify_error is not None,
        error=verify_error,
    )


class _Superseded(Exception):
    """Another path (startup sweep, shutdown) already ended the generation."""
