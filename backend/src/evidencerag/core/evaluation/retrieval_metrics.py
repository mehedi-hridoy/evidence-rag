"""Retrieval metrics at an equal token budget (PRD §10 EVAL-5, EVAL-6; ADR-012).

Pure functions, no I/O. Inputs are the retrieved chunks in rank order (best first)
and the question's gold evidence spans (answerable questions only).

Definitions
-----------
* ``cov(s, H)``: fraction of the characters of span ``s`` lying inside the union of
  the chunks in ``H`` that belong to the same document. Overlapping chunks are
  merged first, so a character is never counted twice.
* Budget fill: ``H_B`` is the longest rank-order prefix whose summed ``token_count``
  is <= B. Selection stops at the first chunk that does not fit (no skipping), so
  ``H_B`` is always a prefix of the ranking and total tokens never exceed B.
* ``Recall@B``: share of gold spans with ``cov(s, H_B) >= theta``.
* ``Hit@B``: 1.0 if any gold span is covered by ``H_B`` (``Recall@B > 0``), else 0.0.
* ``MRR@k``: 1 / position of the first chunk among the top ``k`` ranks that on its own
  covers at least ``theta`` of some gold span; 0.0 if none. Independent of the budget.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from evidencerag.domain.evidence import EvidenceSpan
from evidencerag.domain.ids import DocumentId

# Bumped whenever any metric output changes.
METRIC_VERSION = 1

DEFAULT_THETA = 0.5
DEFAULT_BUDGET = 2000
DEFAULT_MRR_K = 10


class HasTokenCount(Protocol):
    """Anything with a token count, e.g. RetrievedChunk or a stored chunk."""

    @property
    def token_count(self) -> int: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class RetrievedChunk:
    """A retrieved chunk reduced to what metrics need; list position is the rank."""

    document_id: DocumentId
    start: int
    end: int
    token_count: int

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            raise ValueError("start/end must satisfy 0 <= start < end")
        if self.token_count < 1:
            raise ValueError("token_count must be >= 1")


def _check_theta(theta: float) -> None:
    if not 0.0 < theta <= 1.0:
        raise ValueError("theta must be in (0, 1]")


def _check_spans(spans: Sequence[EvidenceSpan]) -> None:
    if not spans:
        raise ValueError("gold spans must not be empty (unanswerable questions are excluded)")


def _check_budget(budget: int) -> None:
    if budget < 1:
        raise ValueError("budget must be >= 1")


def coverage(span: EvidenceSpan, chunks: Sequence[RetrievedChunk]) -> float:
    """Fraction in [0, 1] of ``span``'s characters inside the union of ``chunks``."""
    clipped = sorted(
        (max(c.start, span.start), min(c.end, span.end))
        for c in chunks
        if c.document_id == span.document_id and c.start < span.end and c.end > span.start
    )
    covered = 0
    cur_end = span.start
    for lo, hi in clipped:
        lo = max(lo, cur_end)
        if hi > lo:
            covered += hi - lo
            cur_end = hi
    return covered / (span.end - span.start)


def select_within_budget[T: HasTokenCount](chunks: Sequence[T], budget: int) -> list[T]:
    """Longest rank-order prefix with total ``token_count`` <= ``budget``."""
    _check_budget(budget)
    selected: list[T] = []
    used = 0
    for chunk in chunks:
        if used + chunk.token_count > budget:
            break
        used += chunk.token_count
        selected.append(chunk)
    return selected


def budget_fill(chunks: Sequence[RetrievedChunk], budget: int) -> float:
    """Tokens used by the budgeted selection divided by ``budget``, in [0, 1]."""
    used = sum(c.token_count for c in select_within_budget(chunks, budget))
    return used / budget


def recall_at_budget(
    spans: Sequence[EvidenceSpan],
    chunks: Sequence[RetrievedChunk],
    budget: int = DEFAULT_BUDGET,
    theta: float = DEFAULT_THETA,
) -> float:
    """Share of gold spans covered at least ``theta`` by the chunks within ``budget``."""
    _check_spans(spans)
    _check_theta(theta)
    selected = select_within_budget(chunks, budget)
    return sum(coverage(s, selected) >= theta for s in spans) / len(spans)


def hit_at_budget(
    spans: Sequence[EvidenceSpan],
    chunks: Sequence[RetrievedChunk],
    budget: int = DEFAULT_BUDGET,
    theta: float = DEFAULT_THETA,
) -> float:
    """1.0 if any gold span is covered within ``budget``, else 0.0."""
    return 1.0 if recall_at_budget(spans, chunks, budget, theta) > 0.0 else 0.0


def mrr_at_k(
    spans: Sequence[EvidenceSpan],
    chunks: Sequence[RetrievedChunk],
    k: int = DEFAULT_MRR_K,
    theta: float = DEFAULT_THETA,
) -> float:
    """Reciprocal rank of the first top-``k`` chunk that alone covers any gold span."""
    _check_spans(spans)
    _check_theta(theta)
    if k < 1:
        raise ValueError("k must be >= 1")
    for position, chunk in enumerate(chunks[:k], start=1):
        if any(coverage(s, [chunk]) >= theta for s in spans):
            return 1.0 / position
    return 0.0
