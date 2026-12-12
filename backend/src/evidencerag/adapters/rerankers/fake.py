"""Deterministic fake reranker: scores by query-term overlap, ties keep input order."""

import re
from collections.abc import Sequence

from evidencerag.domain.retrieval import ContextChunk, Hit


class FakeReranker:
    model_id = "fake-reranker"

    def __init__(self) -> None:
        self.calls = 0

    async def rerank(self, query: str, chunks: Sequence[ContextChunk], top_n: int) -> list[Hit]:
        self.calls += 1
        terms = set(re.findall(r"\w+", query.lower()))
        scored = [(float(len(terms & set(re.findall(r"\w+", c.text.lower())))), c) for c in chunks]
        order = sorted(range(len(scored)), key=lambda i: (-scored[i][0], i))[: max(top_n, 0)]
        return [
            Hit(chunk_id=scored[i][1].chunk_id, rank=r, score=scored[i][0])
            for r, i in enumerate(order, start=1)
        ]
