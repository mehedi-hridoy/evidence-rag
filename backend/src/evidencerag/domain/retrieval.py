"""Retrieval results shared by every retriever."""

from dataclasses import dataclass

from evidencerag.domain.ids import ChunkId, DocumentId


@dataclass(frozen=True, slots=True, kw_only=True)
class Hit:
    """One ranked result. ``rank`` is 1-based; ``score`` is from the retriever that made it."""

    chunk_id: ChunkId
    rank: int
    score: float


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextChunk:
    """A chunk selected for the prompt, with its text and its ``cN`` label (ADR-0032 §5)."""

    marker: str  # "c1" .. "cK", in selection (rank) order
    chunk_id: ChunkId
    document_id: DocumentId
    filename: str
    heading_path: tuple[str, ...]
    start: int
    end: int
    token_count: int
    rank: int
    score: float
    text: str
