"""The rerank step between retrieval and the context budget (RET-4)."""

import dataclasses
import time
from collections.abc import Sequence

from evidencerag.domain.pipeline import RerankConfig
from evidencerag.domain.retrieval import ContextChunk, Hit, Reranker
from evidencerag.domain.trace import Hit as TraceHit
from evidencerag.domain.trace import RerankStage


def _trace_hits(hits: Sequence[Hit | ContextChunk]) -> tuple[TraceHit, ...]:
    return tuple(
        TraceHit(chunk=getattr(h, "chunk_id"), rank=h.rank, score=h.score)  # noqa: B009
        for h in hits
    )


async def rerank_chunks(
    reranker: Reranker, query: str, chunks: list[ContextChunk], config: RerankConfig
) -> tuple[list[ContextChunk], RerankStage]:
    """Rerank ``chunks`` (rank order); return them re-ranked, re-labelled c1..cK, plus the stage."""
    started = time.perf_counter()
    hits = await reranker.rerank(query, chunks, config.top_n)
    ms = (time.perf_counter() - started) * 1000.0
    by_id = {c.chunk_id: c for c in chunks}
    out = [
        dataclasses.replace(by_id[h.chunk_id], marker=f"c{i}", rank=h.rank, score=h.score)
        for i, h in enumerate(hits, start=1)
    ]
    stage = RerankStage(
        model=reranker.model_id, inputs=_trace_hits(chunks), hits=_trace_hits(hits), ms=ms
    )
    return out, stage
