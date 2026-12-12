from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from evidencerag.domain.conversation import Conversation, Message
from evidencerag.interfaces.api.cursor import InvalidCursor, decode_keyset, encode_keyset
from evidencerag.interfaces.api.errors import ValidationFailed
from evidencerag.interfaces.api.schemas import (
    CitationOut,
    ConversationListOut,
    ConversationOut,
    CreateConversationRequest,
    GenerationOut,
    MessageListOut,
    MessageOut,
    SendMessageOut,
    SendMessageRequest,
    has_control_chars,
)
from evidencerag.services import conversations as service

router = APIRouter()

MAX_IDEMPOTENCY_KEY_CHARS = 200


def conversation_out(c: Conversation) -> ConversationOut:
    return ConversationOut(
        id=c.id,
        collection_id=c.collection_id,
        pipeline_config_id=c.pipeline_config_id,
        title=c.title,
        created_at=c.created_at,
        last_activity_at=c.last_activity_at,
    )


def message_out(m: Message) -> MessageOut:
    generation = None
    if m.generation is not None:
        g = m.generation
        generation = GenerationOut(
            id=g.id,
            status=g.status.value,
            text=g.text,
            finish_reason=g.finish_reason,
            error=g.error,
            trace_id=g.trace_id,
            started_at=g.started_at,
            finished_at=g.finished_at,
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
                )
                for c in m.citations
            ],
        )
    return MessageOut(
        id=m.id,
        seq=m.seq,
        role=m.role,
        content=m.content,
        created_at=m.created_at,
        generation=generation,
    )


@router.post("/conversations", status_code=201)
async def create_conversation(body: CreateConversationRequest, request: Request) -> ConversationOut:
    state = request.app.state
    conversation = await service.create_conversation(
        state.pool,
        collection_id=body.collection_id,
        pipeline_config_id=body.pipeline_config_id,
        setup=state.chat_setup,
        title=body.title,
    )
    return conversation_out(conversation)


@router.get("/conversations")
async def list_conversations(
    request: Request,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    collection_id: UUID | None = None,
) -> ConversationListOut:
    try:
        after = decode_keyset(cursor) if cursor is not None else None
    except InvalidCursor as exc:
        raise ValidationFailed("Invalid request: query.cursor (invalid_cursor)") from exc
    page = await service.list_conversations(
        request.app.state.pool, after=after, limit=limit, collection_id=collection_id
    )
    return ConversationListOut(
        items=[conversation_out(c) for c in page.items],
        next_cursor=None if page.next_after is None else encode_keyset(*page.next_after),
    )


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: UUID, request: Request) -> ConversationOut:
    return conversation_out(await service.get_conversation(request.app.state.pool, conversation_id))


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
    if idempotency_key is not None and (
        not 1 <= len(idempotency_key) <= MAX_IDEMPOTENCY_KEY_CHARS
        or has_control_chars(idempotency_key)
    ):
        raise ValidationFailed("Invalid request: header.Idempotency-Key (invalid_key)")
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
    )
    return SendMessageOut(
        user_message=message_out(result.user_message),
        assistant_message_id=result.assistant_message_id,
        generation_id=result.generation_id,
        events_url=f"/api/v1/generations/{result.generation_id}/events",
    )
