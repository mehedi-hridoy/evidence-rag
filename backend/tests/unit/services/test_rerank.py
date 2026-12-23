"""RET-4: reranker port behaviour with the fake, config validation, trace stage."""

import asyncio
from uuid import UUID

import pytest

from evidencerag.adapters.rerankers.cross_encoder import CrossEncoderReranker
from evidencerag.adapters.rerankers.factory import make_reranker
from evidencerag.adapters.rerankers.fake import FakeReranker
from evidencerag.domain.ids import ChunkId, DocumentId, IndexBuildId
from evidencerag.domain.pipeline import (
    RerankConfig,
    RetrievalConfig,
    normalize_pipeline_config,
)
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.trace import RerankStage, Trace
from evidencerag.services.rerank import rerank_chunks

TEXTS = ["apples are red", "the cat sat on the mat", "a cat and a dog"]


def chunk(i: int, text: str) -> ContextChunk:
    return ContextChunk(
        marker=f"c{i}",
        chunk_id=ChunkId(UUID(int=i)),
        document_id=DocumentId(UUID(int=100)),
        filename="f.md",
        heading_path=(),
        start=0,
        end=len(text),
        token_count=3,
        rank=i,
        score=1.0 / i,
        text=text,
    )


CHUNKS = [chunk(i, t) for i, t in enumerate(TEXTS, start=1)]
CFG = RerankConfig(enabled=True, top_n=2)


def test_fake_reorders_and_respects_top_n() -> None:
    # query terms {cat, dog}: overlaps are 0, 1 ("cat"), 2 ("cat","dog") -> order 3, 2, 1
    hits = asyncio.run(FakeReranker().rerank("cat dog", CHUNKS, 3))
    assert [h.chunk_id for h in hits] == [
        CHUNKS[2].chunk_id,
        CHUNKS[1].chunk_id,
        CHUNKS[0].chunk_id,
    ]
    assert [h.rank for h in hits] == [1, 2, 3]
    assert [h.score for h in hits] == [2.0, 1.0, 0.0]
    top = asyncio.run(FakeReranker().rerank("cat dog", CHUNKS, 2))
    assert [h.chunk_id for h in top] == [CHUNKS[2].chunk_id, CHUNKS[1].chunk_id]


def test_fake_ties_keep_input_order_and_keeps_hits() -> None:
    hits = asyncio.run(FakeReranker().rerank("zzz", CHUNKS, 10))
    assert [h.chunk_id for h in hits] == [c.chunk_id for c in CHUNKS]
    assert asyncio.run(FakeReranker().rerank("x", [], 5)) == []


def test_rerank_chunks_relabels_and_records_stage() -> None:
    out, stage = asyncio.run(rerank_chunks(FakeReranker(), "cat dog", list(CHUNKS), CFG))
    # top_n = 2: chunks 1, 2 are scored (0, 1 overlap) -> order 2, 1; chunk 3 is the untouched tail
    assert [c.chunk_id for c in out] == [CHUNKS[1].chunk_id, CHUNKS[0].chunk_id, CHUNKS[2].chunk_id]
    assert [c.marker for c in out] == ["c1", "c2", "c3"]
    assert [c.rank for c in out] == [1, 2, 3]
    assert out[0].text == TEXTS[1]
    assert out[2].score == CHUNKS[2].score  # tail keeps its original score
    assert [h.rank for h in stage.inputs] == [1, 2, 3]
    assert [h.chunk for h in stage.hits] == [c.chunk_id for c in out]
    assert [h.score for h in stage.hits] == [1.0, 0.0, CHUNKS[2].score]
    assert stage.model == "fake-reranker" and stage.ms >= 0


def test_trace_stage_round_trips_and_is_the_final_ranking() -> None:
    _, stage = _run()
    t = Trace(
        origin="chat", build_id=IndexBuildId(UUID(int=9)), config_hash="h", query="q", rerank=stage
    )
    doc = t.to_json()
    assert set(doc["stages"]["reranked"]) == {"model", "inputs", "hits", "ms"}
    assert Trace.from_json(doc) == t
    assert t.ranked_hits() == stage.hits
    other = Trace(
        origin="chat",
        build_id=IndexBuildId(UUID(int=9)),
        config_hash="h",
        query="q",
        rerank=RerankStage(model=stage.model, inputs=stage.inputs, hits=stage.hits, ms=99.0),
    )
    assert t.det_hash() == other.det_hash()


def _run() -> tuple[list[ContextChunk], RerankStage]:
    return asyncio.run(rerank_chunks(FakeReranker(), "cat dog", list(CHUNKS), CFG))


def test_config_defaults_round_trip_and_absent_by_default() -> None:
    assert "rerank" not in normalize_pipeline_config({})
    body = normalize_pipeline_config({"rerank": {"enabled": True}})
    assert body["rerank"] == {"enabled": True, "top_n": 20}
    cfg = RetrievalConfig.from_normalized(body)
    assert cfg.rerank == RerankConfig(enabled=True, top_n=20)
    assert cfg.to_body()["rerank"] == body["rerank"]


@pytest.mark.parametrize(
    "rerank",
    [
        "yes",
        {"enabled": "true"},
        {"top_n": 0},
        {"top_n": True},
        {"nope": 1},
        {"model": "x"},
    ],
)
def test_config_rejected(rerank: object) -> None:
    with pytest.raises(ValueError, match="rerank"):
        normalize_pipeline_config({"rerank": rerank})


def test_cross_encoder_with_injected_model() -> None:
    class M:
        kwargs: dict[str, object] = {}

        def predict(self, pairs: list[tuple[str, str]], **kwargs: object) -> list[float]:
            M.kwargs = kwargs
            return [float(len(t)) for _, t in pairs]

    hits = asyncio.run(CrossEncoderReranker(model=M()).rerank("q", CHUNKS, 2))
    assert M.kwargs == {"batch_size": 1}
    assert [h.chunk_id for h in hits] == [CHUNKS[1].chunk_id, CHUNKS[2].chunk_id]
    assert hits[0].score == float(len(TEXTS[1]))


def test_cross_encoder_loads_with_identity_activation(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    seen: dict[str, object] = {}

    class FakeCE:
        def __init__(self, model_id: str, **kwargs: object) -> None:
            seen.update(kwargs)

    class Identity: ...

    torch_mod = types.ModuleType("torch")
    torch_mod.nn = types.SimpleNamespace(Identity=Identity)  # type: ignore[attr-defined]
    st_mod = types.ModuleType("sentence_transformers")
    st_mod.CrossEncoder = FakeCE  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.setitem(sys.modules, "sentence_transformers", st_mod)
    monkeypatch.setattr(
        "evidencerag.adapters.embedders.e5._configure_torch", lambda: None, raising=False
    )
    CrossEncoderReranker()._load()
    assert isinstance(seen["activation_fn"], Identity)
    assert seen["device"] == "cpu"


def test_factory_fake() -> None:
    assert isinstance(make_reranker("fake"), FakeReranker)


@pytest.mark.model
def test_real_model_prefers_relevant_chunk() -> None:
    pytest.importorskip("sentence_transformers")
    hits = asyncio.run(make_reranker("cross_encoder").rerank("what sat on the mat?", CHUNKS, 3))
    assert hits[0].chunk_id == CHUNKS[1].chunk_id


def test_rerank_chunks_keeps_tail_in_original_order() -> None:
    more = [*CHUNKS, chunk(4, "zzz"), chunk(5, "yyy")]
    out, _ = asyncio.run(rerank_chunks(FakeReranker(), "cat dog", more, CFG))
    assert [c.chunk_id for c in out[2:]] == [c.chunk_id for c in more[2:]]
    assert sorted(c.chunk_id for c in out) == sorted(c.chunk_id for c in more)  # nothing dropped
