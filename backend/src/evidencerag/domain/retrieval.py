"""Retrieval results shared by every retriever."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from evidencerag.domain.ids import ChunkId, DocumentId


@dataclass(frozen=True, slots=True, kw_only=True)
class Hit:
    """One ranked result. ``rank`` is 1-based; ``score`` is from the retriever that made it."""

    chunk_id: ChunkId
    rank: int
    score: float


@dataclass(frozen=True, slots=True, kw_only=True)
class LabelledHit:
    """A hit with its document's language label (ADR-0048)."""

    hit: Hit
    language: str | None  # documents.language: "en" | "bn" | "other" | None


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


class Reranker(Protocol):
    """Re-scores retrieved chunks against the query (RET-4).

    Takes ``ContextChunk``s because a cross-encoder needs the text, which ``Hit`` lacks. Returns
    at most ``top_n`` hits, best first, ranks 1..n, scores from the reranker (raw
    logits for the cross-encoder: any real number, not 0..1). Every returned
    chunk comes from the input. Ties keep input order (determinism).
    """

    model_id: str

    async def rerank(self, query: str, chunks: Sequence[ContextChunk], top_n: int) -> list[Hit]: ...
