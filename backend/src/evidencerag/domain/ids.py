"""Identifier types. UUIDs are minted by Postgres (ADR-0020); the app never mints them."""

from typing import NewType
from uuid import UUID

CollectionId = NewType("CollectionId", UUID)
DocumentId = NewType("DocumentId", UUID)
IndexBuildId = NewType("IndexBuildId", UUID)
ChunkId = NewType("ChunkId", UUID)
QuestionId = NewType("QuestionId", str)  # golden keys such as "fa-017"
TraceId = NewType("TraceId", UUID)
RunId = NewType("RunId", UUID)
ConversationId = NewType("ConversationId", UUID)
MessageId = NewType("MessageId", UUID)
GenerationId = NewType("GenerationId", UUID)
PipelineConfigId = NewType("PipelineConfigId", UUID)
