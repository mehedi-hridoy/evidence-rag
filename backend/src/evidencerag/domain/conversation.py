"""Chat entities: conversations, messages, generations and citations (ADR-0030)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from evidencerag.domain.ids import (
    ChunkId,
    CollectionId,
    ConversationId,
    DocumentId,
    GenerationId,
    IndexBuildId,
    MessageId,
    PipelineConfigId,
    TraceId,
)


class GenerationStatus(StrEnum):
    STREAMING = "streaming"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"

    @property
    def terminal(self) -> bool:
        return self is not GenerationStatus.STREAMING


@dataclass(frozen=True, slots=True, kw_only=True)
class Turn:
    """One history turn handed to the prompt."""

    role: Literal["user", "assistant"]
    text: str
    id: UUID | None = None  # the message id; recorded in the trace when the turn is dropped
    general: bool = False  # of a general answer (ADR-0065): never shown beside passages


@dataclass(frozen=True, slots=True, kw_only=True)
class Conversation:
    id: ConversationId
    collection_id: CollectionId
    pipeline_config_id: PipelineConfigId
    title: str | None
    created_at: datetime
    last_activity_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class Citation:
    """A ``[cN]`` marker in one sentence, resolved to a chunk span when it matches one."""

    sentence_idx: int
    sentence_start: int
    sentence_end: int
    marker: str
    chunk_id: ChunkId | None = None
    document_id: DocumentId | None = None
    filename: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    verdict: str | None = None
    location: str | None = None  # "Viruses, page 5"; set when read back, not stored


@dataclass(frozen=True, slots=True, kw_only=True)
class Generation:
    id: GenerationId
    message_id: MessageId
    conversation_id: ConversationId
    build_id: IndexBuildId
    trace_id: TraceId | None
    status: GenerationStatus
    text: str
    finish_reason: str | None
    error: str | None
    last_event_seq: int | None
    started_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Message:
    id: MessageId
    conversation_id: ConversationId
    seq: int
    role: Literal["user", "assistant"]
    content: str | None
    created_at: datetime
    generation: Generation | None = None
    citations: tuple[Citation, ...] = ()
    generation_count: int = 0
