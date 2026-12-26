"""The one retrieval path (ADR-0035): vector, BM25 or hybrid, used by chat and runs."""

import time
from dataclasses import dataclass

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.storage.vector_search import search_build
from evidencerag.core.embedding import Embedder
from evidencerag.core.lexical.tokenize import TOKENIZER_VERSION
from evidencerag.core.retrieval.rrf import rrf
from evidencerag.domain.index_build import IndexBuild
from evidencerag.domain.pipeline import RetrievalConfig
from evidencerag.domain.retrieval import Hit
from evidencerag.domain.trace import Bm25Stage, RankingStage
from evidencerag.domain.trace import Hit as TraceHit
from evidencerag.services.lexical_index import LexicalIndexCache

Conn = AsyncConnection[TupleRow]


@dataclass(frozen=True, slots=True, kw_only=True)
class Retrieved:
    hits: list[Hit]  # the final ranking: fused if hybrid, else the single retriever's
    vector: RankingStage | None
    bm25: Bm25Stage | None
    fused: RankingStage | None


def _ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000.0


def _trace_hits(hits: list[Hit]) -> tuple[TraceHit, ...]:
    return tuple(TraceHit(chunk=h.chunk_id, rank=h.rank, score=h.score) for h in hits)


async def retrieve(
    conn: Conn,
    *,
    build: IndexBuild,
    query: str,
    config: RetrievalConfig,
    embedder: Embedder,
    lexical: LexicalIndexCache,
) -> Retrieved:
    hybrid = config.retriever == "hybrid"
    vector_hits: list[Hit] | None = None
    bm25_hits: list[Hit] | None = None
    vector_stage = bm25_stage = fused_stage = None

    if config.retriever in ("vector", "hybrid"):
        started = time.perf_counter()
        [vec] = await embedder.embed("query", [query])
        depth = config.vector_k if hybrid else config.k
        assert depth is not None
        vector_hits = await search_build(conn, build=build, query=vec, k=depth)
        vector_stage = RankingStage(hits=_trace_hits(vector_hits), ms=_ms(started))

    if config.retriever in ("bm25", "hybrid"):
        assert config.bm25_stopwords is not None
        assert config.bm25_k1 is not None and config.bm25_b is not None
        index = await lexical.get(conn, build.id, config.bm25_stopwords)
        depth = config.bm25_k if hybrid else config.k
        assert depth is not None
        started = time.perf_counter()
        bm25_hits = index.search(query, k=depth, k1=config.bm25_k1, b=config.bm25_b)
        bm25_stage = Bm25Stage(
            hits=_trace_hits(bm25_hits), ms=_ms(started), tokenizer_version=TOKENIZER_VERSION
        )

    if hybrid:
        assert vector_hits is not None and bm25_hits is not None and config.rrf_k is not None
        started = time.perf_counter()
        final = rrf([vector_hits, bm25_hits], k=config.rrf_k, limit=config.k)
        fused_stage = RankingStage(hits=_trace_hits(final), ms=_ms(started))
    else:
        final = vector_hits if vector_hits is not None else bm25_hits or []
    return Retrieved(hits=final, vector=vector_stage, bm25=bm25_stage, fused=fused_stage)
