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
    """Rerank the first ``top_n`` of ``chunks`` (rank order); the rest follow unchanged.

    Returns the full final ranking, re-ranked and re-labelled c1..cK (the tail keeps its original
    order and scores; only rank and marker move), plus the stage: ``inputs`` is the full input
    ranking, ``hits`` the full output (head with reranker scores, tail with original scores).
    ``query`` must be the one retrieval used.
    """
    head, tail = chunks[: config.top_n], chunks[config.top_n :]
    started = time.perf_counter()
    reranked = await reranker.rerank(query, head, len(head))
    ms = (time.perf_counter() - started) * 1000.0
    by_id = {c.chunk_id: c for c in head}
    out = [dataclasses.replace(by_id[h.chunk_id], score=h.score) for h in reranked] + tail
    out = [dataclasses.replace(c, marker=f"c{i}", rank=i) for i, c in enumerate(out, start=1)]
    stage = RerankStage(
        model=reranker.model_id, inputs=_trace_hits(chunks), hits=_trace_hits(out), ms=ms
    )
    return out, stage
