"""Reciprocal rank fusion (ADR-0035). Pure.

``score(d) = sum over lists r of 1 / (k + rank_r(d))``, summed in list order. Ties are broken by
first appearance when walking the lists in order. Ranks of the result are renumbered from 1.
"""

from collections.abc import Sequence

from evidencerag.domain.ids import ChunkId
from evidencerag.domain.retrieval import Hit


def rrf(rankings: Sequence[Sequence[Hit]], *, k: int = 60, limit: int) -> list[Hit]:
    """Fuse ranked lists into one, truncated to ``limit``. Uses each hit's list position."""
    if k < 1:
        raise ValueError("k must be >= 1")
    if limit < 1:
        raise ValueError("limit must be >= 1")
    scores: dict[ChunkId, float] = {}  # insertion order = first appearance
    for ranking in rankings:
        for position, hit in enumerate(ranking, start=1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (k + position)
    ordered = sorted(scores.items(), key=lambda kv: -kv[1])  # stable: ties keep first appearance
    return [Hit(chunk_id=c, rank=i + 1, score=s) for i, (c, s) in enumerate(ordered[:limit])]
