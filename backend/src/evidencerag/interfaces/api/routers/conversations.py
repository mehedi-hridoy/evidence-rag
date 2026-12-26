import unicodedata
from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from evidencerag.core.language import text_language
from evidencerag.domain.conversation import Citation, Conversation, Generation, Message
from evidencerag.interfaces.api.cursor import InvalidCursor, decode_keyset, encode_keyset
from evidencerag.interfaces.api.demo import meter
from evidencerag.interfaces.api.errors import ValidationFailed
from evidencerag.interfaces.api.schemas import (
    CitationOut,
    ConversationListOut,
    ConversationOut,
    CreateConversationRequest,
    GenerationListOut,
    GenerationOut,
    MessageListOut,
    MessageOut,
    RenameConversationRequest,
    SendMessageOut,
    SendMessageRequest,
    has_control_chars,
)
from evidencerag.services import conversations as service

router = APIRouter()

MAX_IDEMPOTENCY_KEY_CHARS = 200
MAX_SEARCH_CHARS = 200


def _check_key(key: str | None) -> None:
    if key is not None and (
        not 1 <= len(key) <= MAX_IDEMPOTENCY_KEY_CHARS or has_control_chars(key)
    ):
        raise ValidationFailed("Invalid request: header.Idempotency-Key (invalid_key)")


def _blank(text: str) -> bool:
    """Nothing visible: only spaces and invisible format characters (ZWJ, ZWNJ, ZWSP, BOM)."""
    return all(ch.isspace() or unicodedata.category(ch) == "Cf" for ch in text)


def conversation_out(c: Conversation) -> ConversationOut:
    return ConversationOut(
        id=c.id,
        collection_id=c.collection_id,
        pipeline_config_id=c.pipeline_config_id,
        title=c.title,
        created_at=c.created_at,
        last_activity_at=c.last_activity_at,
    )


def generation_out(g: Generation, citations: Sequence[Citation]) -> GenerationOut:
    return GenerationOut(
        id=g.id,
        status=g.status.value,
        text=g.text,
        finish_reason=g.finish_reason,
        error=g.error,
        trace_id=g.trace_id,
        started_at=g.started_at,
        finished_at=g.finished_at,
        language=text_language(g.text or ""),
        citations=[
            CitationOut(
                sentence_idx=c.sentence_idx,
                sentence_start=c.sentence_start,
                sentence_end=c.sentence_end,
                marker=c.marker,
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                filename=c.filename,
                start_char=c.start_char,
                end_char=c.end_char,
                verdict=c.verdict,
                location=c.location,
            )
            for c in citations
        ],
    )


def message_out(m: Message) -> MessageOut:
    generation = None if m.generation is None else generation_out(m.generation, m.citations)
    # The text the UI shows: the user's content, or the assistant's generation text.
    shown = m.content if m.role == "user" else (m.generation.text if m.generation else m.content)
    return MessageOut(
        id=m.id,
        seq=m.seq,
        role=m.role,
        content=m.content,
        created_at=m.created_at,
        generation=generation,
        generation_count=m.generation_count,
        language=text_language(shown or ""),
    )


@router.post("/conversations", status_code=201)
async def create_conversation(body: CreateConversationRequest, request: Request) -> ConversationOut:
    state = request.app.state
    conversation = await service.create_conversation(
        state.pool,
        visitor=request.state.visitor,
        collection_id=body.collection_id,
        pipeline_config_id=body.pipeline_config_id,
        setup=state.chat_setup,
        title=body.title,
        meter=meter(request),
    )
    return conversation_out(conversation)


@router.get("/conversations")
async def list_conversations(
    request: Request,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    collection_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=MAX_SEARCH_CHARS)] = None,
) -> ConversationListOut:
    if q is not None and (_blank(q) or has_control_chars(q)):
        raise ValidationFailed("Invalid request: query.q (invalid_query)")
    try:
        after = decode_keyset(cursor) if cursor is not None else None
    except InvalidCursor as exc:
        raise ValidationFailed("Invalid request: query.cursor (invalid_cursor)") from exc
    page = await service.list_conversations(
        request.app.state.pool,
        visitor=request.state.visitor,
        after=after,
        limit=limit,
        collection_id=collection_id,
        q=q,
    )
    return ConversationListOut(
        items=[conversation_out(c) for c in page.items],
        next_cursor=None if page.next_after is None else encode_keyset(*page.next_after),
    )


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: UUID, request: Request) -> ConversationOut:
    return conversation_out(await service.get_conversation(request.app.state.pool, conversation_id))


@router.patch("/conversations/{conversation_id}")
async def rename_conversation(
    conversation_id: UUID, body: RenameConversationRequest, request: Request
) -> ConversationOut:
    return conversation_out(
        await service.rename_conversation(request.app.state.pool, conversation_id, body.title)
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: UUID, request: Request) -> None:
    state = request.app.state
    await service.delete_conversation(state.pool, state.registry, conversation_id)


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: UUID,
    request: Request,
    before_seq: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> MessageListOut:
    page = await service.list_messages(
        request.app.state.pool, conversation_id, before_seq=before_seq, limit=limit
    )
    return MessageListOut(
        items=[message_out(m) for m in page.items], next_before_seq=page.next_before_seq
    )


@router.post("/conversations/{conversation_id}/messages", status_code=202)
async def send_message(
    conversation_id: UUID,
    body: SendMessageRequest,
    request: Request,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> SendMessageOut:
    _check_key(idempotency_key)
    state = request.app.state
    result = await service.send_message(
        state.pool,
        state.registry,
        state.engine_deps,
        state.settings,
        state.chat_setup,
        conversation_id,
        body.content,
        idempotency_key,
        meter=meter(request),
    )
    return SendMessageOut(
        user_message=message_out(result.user_message),
        assistant_message_id=result.assistant_message_id,
        generation_id=result.generation_id,
        events_url=f"/api/v1/generations/{result.generation_id}/events",
    )


@router.post("/messages/{assistant_message_id}/regenerate", status_code=202)
async def regenerate_message(
    assistant_message_id: UUID,
    request: Request,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> SendMessageOut:
    _check_key(idempotency_key)
    state = request.app.state
    result = await service.regenerate_message(
        state.pool,
        state.registry,
        state.engine_deps,
        state.settings,
        state.chat_setup,
        assistant_message_id,
        idempotency_key,
        meter=meter(request),
    )
    return SendMessageOut(
        user_message=message_out(result.user_message),
        assistant_message_id=result.assistant_message_id,
        generation_id=result.generation_id,
        events_url=f"/api/v1/generations/{result.generation_id}/events",
    )


@router.get("/messages/{message_id}/generations")
async def list_generations(message_id: UUID, request: Request) -> GenerationListOut:
    items = await service.list_generations(request.app.state.pool, message_id)
    return GenerationListOut(items=[generation_out(g, c) for g, c in items])
