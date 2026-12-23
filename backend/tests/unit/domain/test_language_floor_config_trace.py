"""ADR-0048: the optional ``language_floor`` config block and trace stage."""

from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest

from evidencerag.domain.ids import ChunkId, IndexBuildId
from evidencerag.domain.pipeline import (
    ChatConfig,
    LanguageFloorConfig,
    RetrievalConfig,
    normalize_pipeline_config,
    normalized_config_hash,
)
from evidencerag.domain.trace import Hit, LanguageFloorStage, RankingStage, RerankStage, Trace

# configs/baseline.yaml (same hash as an empty config), pinned before ADR-0048.
BASELINE_HASH = "3938799c2966eaddfd64af247bf568cff5bc8a4e2f2bce36a072ff1866742d9f"
# det_hash of _trace() computed on the commit before ADR-0048 (1c38299).
DET_HASH_WITHOUT_STAGE = "55aa955078b1d496274722181f69ad297c0ffde8e76ba223093e020acf005273"

ON = {"enabled": True, "every": 4}


def test_absent_block_keeps_the_body_and_the_hash() -> None:
    body, digest = normalized_config_hash({"retrieval_k": 20, "budget_tokens": 2000})
    assert "language_floor" not in body and digest == BASELINE_HASH
    assert RetrievalConfig.from_normalized(body).language_floor is None
    assert "language_floor" not in RetrievalConfig.from_normalized(body).to_body()


def test_empty_block_gives_the_defaults_and_changes_the_hash() -> None:
    body, digest = normalized_config_hash({"language_floor": {}})
    assert body["language_floor"] == {"enabled": False, "every": 4}
    assert digest != BASELINE_HASH
    assert RetrievalConfig.from_normalized(body).language_floor == LanguageFloorConfig(
        enabled=False, every=4
    )


@pytest.mark.parametrize(
    ("body", "msg"),
    [
        ({"language_floor": True}, "language_floor must be an object"),
        ({"language_floor": None}, "language_floor must be an object"),
        ({"language_floor": {"ratio": 3}}, "unknown language_floor keys: ratio"),
        ({"language_floor": {"enabled": 1}}, "enabled must be a boolean"),
        ({"language_floor": {"every": 1}}, "every must be an integer >= 2"),
        ({"language_floor": {"every": True}}, "every must be an integer >= 2"),
        ({"language_floor": {"every": 4.0}}, "every must be an integer >= 2"),
        ({"language_floor": {"every": "4"}}, "every must be an integer >= 2"),
        (
            {"retriever": "hybrid", "language_floor": {}},
            "language_floor does not apply to retriever 'hybrid'",
        ),
        (
            {"retriever": "bm25", "language_floor": ON},
            "language_floor does not apply to retriever 'bm25'",
        ),
        ({"language_floor": ON, "rerank": {"enabled": True}}, "enabled rerank"),
    ],
)
def test_rejected(body: dict[str, Any], msg: str) -> None:
    with pytest.raises(ValueError, match=msg):
        normalize_pipeline_config(body)


@pytest.mark.parametrize(
    "body",
    [
        {"language_floor": ON, "rerank": {"enabled": False}},
        {"language_floor": {"enabled": False}, "rerank": {"enabled": True}},
    ],
)
def test_one_disabled_block_may_sit_next_to_the_other(body: dict[str, Any]) -> None:
    normalize_pipeline_config(body)


def test_chat_config_round_trip() -> None:
    body, digest = normalized_config_hash({"model": "m", "language_floor": ON})
    config = ChatConfig.from_body(body, digest)
    assert config.retrieval.language_floor == LanguageFloorConfig(enabled=True, every=4)
    assert config.to_body() == body


def _hits(*chunks: int) -> tuple[Hit, ...]:
    return tuple(
        Hit(chunk=ChunkId(UUID(int=c)), rank=i + 1, score=0.5 - i / 10)
        for i, c in enumerate(chunks)
    )


def _trace(**stages: Any) -> Trace:
    return Trace(
        origin="eval",
        build_id=IndexBuildId(UUID(int=9)),
        config_hash="c",
        query="q",
        vector=RankingStage(hits=_hits(1), ms=1.0),
        **stages,
    )


def _floor(ms: float = 0.5) -> LanguageFloorStage:
    return LanguageFloorStage(hits=_hits(1, 2, 3), languages=("en", "bn", None), ms=ms)


def test_trace_round_trip() -> None:
    trace = _trace(language_floor=_floor())
    stage = trace.to_json()["stages"]["language_floor"]
    assert sorted(stage) == ["hits", "languages", "ms"]
    assert stage["languages"] == ["en", "bn", None]
    assert Trace.from_json(trace.to_json()) == trace


def test_ranked_hits_order() -> None:
    fused = RankingStage(hits=_hits(4), ms=0.0)
    rerank = RerankStage(model="m", inputs=_hits(1), hits=_hits(5), ms=0.0)
    floored = _trace(language_floor=_floor())
    assert floored.ranked_hits() == _floor().hits
    assert replace(floored, fused=fused).ranked_hits() == fused.hits
    assert replace(floored, fused=fused, rerank=rerank).ranked_hits() == rerank.hits


def test_length_mismatch_is_rejected() -> None:
    with pytest.raises(ValueError, match="same length"):
        LanguageFloorStage(hits=_hits(1, 2), languages=("en",), ms=0.0)


@pytest.mark.parametrize("ms", [-1.0, float("nan"), float("inf")])
def test_bad_timing_is_rejected(ms: float) -> None:
    with pytest.raises(ValueError, match="ms must be"):
        _floor(ms)


def test_det_hash_ignores_the_merge_time_and_is_unchanged_without_the_stage() -> None:
    assert (
        _trace(language_floor=_floor(1.0)).det_hash()
        == _trace(language_floor=_floor(7.0)).det_hash()
    )
    assert _trace().det_hash() == DET_HASH_WITHOUT_STAGE
    assert "language_floor" not in _trace().to_json()["stages"]
