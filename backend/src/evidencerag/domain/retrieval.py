"""Retrieval results shared by every retriever."""

from dataclasses import dataclass

from evidencerag.domain.ids import ChunkId


@dataclass(frozen=True, slots=True, kw_only=True)
class Hit:
    """One ranked result. ``rank`` is 1-based; ``score`` is cosine similarity."""

    chunk_id: ChunkId
    rank: int
    score: float
