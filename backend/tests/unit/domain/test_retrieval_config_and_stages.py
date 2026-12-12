"""ADR-0035: config keys filled only where they apply, ranked_hits, trace stages."""

from uuid import UUID

import pytest

from evidencerag.domain.ids import ChunkId, IndexBuildId
from evidencerag.domain.pipeline import (
    ChatConfig,
    RetrievalConfig,
    normalize_pipeline_config,
    normalized_config_hash,
)
from evidencerag.domain.trace import Bm25Stage, Hit, RankingStage, Trace

C1, C2 = ChunkId(UUID(int=1)), ChunkId(UUID(int=2))
BM25 = {"bm25_k1": 1.2, "bm25_b": 0.75, "bm25_stopwords": "none"}
HYBRID = {**BM25, "vector_k": 50, "bm25_k": 50, "rrf_k": 60}


def test_defaults_per_retriever() -> None:
    assert normalize_pipeline_config({}) == {
        "retriever": "vector",
        "retrieval_k": 20,
        "budget_tokens": 2000,
        "history_max_turns": 6,
        "history_max_tokens": 1000,
        "max_output_tokens": 600,
        "temperature": 0.0,
    }
    b = normalize_pipeline_config({"retriever": "bm25"})
    assert {k: b[k] for k in BM25} == BM25 and "rrf_k" not in b and "vector_k" not in b
    h = normalize_pipeline_config({"retriever": "hybrid"})
    assert {k: h[k] for k in HYBRID} == HYBRID


@pytest.mark.parametrize(
    ("body", "msg"),
    [
        ({"bm25_k1": 1.2}, "bm25_k1 does not apply to retriever 'vector'"),
        ({"retriever": "bm25", "rrf_k": 60}, "rrf_k does not apply to retriever 'bm25'"),
        ({"retriever": "bm25", "vector_k": 5}, "vector_k does not apply"),
        ({"retriever": "vector", "bm25_stopwords": "none"}, "does not apply"),
        ({"retriever": "dense"}, "retriever must be one of"),
        ({"retriever": 1}, "retriever must be one of"),
        ({"retriever": "bm25", "bm25_k1": 0}, "bm25_k1 must be > 0"),
        ({"retriever": "bm25", "bm25_k1": True}, "bm25_k1 must be a number"),
        ({"retriever": "bm25", "bm25_k1": 10**400}, "bm25_k1 must be a number"),
        ({"retriever": "bm25", "bm25_b": 1.5}, "bm25_b must be between 0 and 1"),
        ({"retriever": "bm25", "bm25_stopwords": "french"}, "bm25_stopwords"),
        ({"retriever": "hybrid", "rrf_k": 0}, "rrf_k must be an integer >= 1"),
        ({"retriever": "hybrid", "vector_k": 1.5}, "vector_k must be an integer"),
        ({"retriever": "hybrid", "bm25_k": True}, "bm25_k must be an integer"),
    ],
)
def test_rejected(body: dict[str, object], msg: str) -> None:
    with pytest.raises(ValueError, match=msg):
        normalize_pipeline_config(body)


def test_floats_stored_as_floats_and_hash_is_stable() -> None:
    n = normalize_pipeline_config({"retriever": "bm25", "bm25_k1": 2, "bm25_b": 1})
    assert isinstance(n["bm25_k1"], float) and isinstance(n["bm25_b"], float)
    assert normalized_config_hash({})[1] == normalized_config_hash({"retriever": "vector"})[1]
    assert (
        normalized_config_hash({"retriever": "hybrid"})[1]
        == normalized_config_hash({"retriever": "hybrid", **HYBRID})[1]
    )
    assert normalized_config_hash({})[1] != normalized_config_hash({"retriever": "bm25"})[1]


def test_retrieval_config_view() -> None:
    cfg = RetrievalConfig.from_normalized(normalize_pipeline_config({"retriever": "hybrid"}))
    assert (cfg.retriever, cfg.k, cfg.vector_k, cfg.bm25_k, cfg.rrf_k) == ("hybrid", 20, 50, 50, 60)
    v = RetrievalConfig.from_normalized(normalize_pipeline_config({}))
    assert (v.bm25_k1, v.bm25_b, v.bm25_stopwords, v.vector_k, v.rrf_k) == (None,) * 5


@pytest.mark.parametrize("retriever", ["vector", "bm25", "hybrid"])
def test_chat_config_round_trip(retriever: str) -> None:
    body, digest = normalized_config_hash({"model": "m", "retriever": retriever, "retrieval_k": 7})
    chat = ChatConfig.from_body(body, digest)
    assert chat.to_body() == body
    assert (chat.retrieval_k, chat.budget_tokens) == (7, 2000)
    assert chat.retrieval.retriever == retriever


def hits(*chunks: ChunkId) -> tuple[Hit, ...]:
    return tuple(Hit(chunk=c, rank=i + 1, score=1.0 / (i + 1)) for i, c in enumerate(chunks))


def trace(**stages: object) -> Trace:
    return Trace(
        origin="eval",
        build_id=IndexBuildId(UUID(int=9)),
        config_hash="h",
        query="q",
        **stages,  # type: ignore[arg-type]
    )


def test_ranked_hits_prefers_fused_then_vector_then_bm25() -> None:
    v = RankingStage(hits=hits(C1), ms=1.0)
    b = Bm25Stage(hits=hits(C2), ms=1.0, tokenizer_version=1)
    f = RankingStage(hits=hits(C2, C1), ms=0.1)
    assert trace().ranked_hits() is None
    assert trace(vector=v).ranked_hits() == v.hits
    assert trace(bm25=b).ranked_hits() == b.hits
    assert trace(vector=v, bm25=b, fused=f).ranked_hits() == f.hits


def test_trace_round_trip_and_det_hash_ignores_ms() -> None:
    def make(ms: float) -> Trace:
        return trace(
            vector=RankingStage(hits=hits(C1, C2), ms=ms),
            bm25=Bm25Stage(hits=hits(C2), ms=ms, tokenizer_version=1),
            fused=RankingStage(hits=hits(C2, C1), ms=ms),
        )

    t = make(1.5)
    doc = t.to_json()
    assert list(doc["stages"]) == ["vector", "bm25", "fused"]
    assert doc["stages"]["bm25"]["tokenizer_version"] == 1
    assert Trace.from_json(doc) == t
    assert make(1.5).det_hash() == make(99.0).det_hash()
    other = trace(bm25=Bm25Stage(hits=hits(C2), ms=1.0, tokenizer_version=2))
    same = trace(bm25=Bm25Stage(hits=hits(C2), ms=1.0, tokenizer_version=1))
    assert other.det_hash() != same.det_hash()


@pytest.mark.parametrize("bad", [{"enabled": 1}, {"enabled": "yes"}, {"extra": True}, "on", None])
def test_rewrite_config_is_strict(bad: object) -> None:
    with pytest.raises(ValueError, match="rewrite"):
        normalize_pipeline_config({"rewrite": bad})


def test_rewrite_config_is_optional_and_absent_means_no_rewrite() -> None:
    assert "rewrite" not in normalize_pipeline_config({})
    body, h = normalized_config_hash({"model": "m"})
    cfg = ChatConfig.from_body(body, h)
    assert cfg.rewrite_enabled is None and "rewrite" not in cfg.to_body()


def test_rewrite_config_defaults_and_roundtrip() -> None:
    assert normalize_pipeline_config({"rewrite": {}})["rewrite"] == {"enabled": True}
    body, h = normalized_config_hash({"model": "m", "rewrite": {"enabled": False}})
    cfg = ChatConfig.from_body(body, h)
    assert cfg.rewrite_enabled is False and cfg.to_body()["rewrite"] == {"enabled": False}
