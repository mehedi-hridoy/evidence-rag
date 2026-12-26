import dataclasses
import json
from typing import Any
from uuid import UUID

import pytest

from evidencerag.domain.canonical import canonical_json, pipeline_config_hash, sha256_hex
from evidencerag.domain.ids import ChunkId, IndexBuildId
from evidencerag.domain.trace import (
    TRACE_SCHEMA_VERSION,
    ContextStage,
    Hit,
    Trace,
    UnknownTraceVersionError,
    VectorStage,
    deterministic_view,
)

C1 = ChunkId(UUID("00000000-0000-7000-8000-0000000000c1"))
C2 = ChunkId(UUID("00000000-0000-7000-8000-0000000000c2"))
B = IndexBuildId(UUID("00000000-0000-7000-8000-0000000000b1"))
CID1 = "00000000-0000-7000-8000-0000000000c1"


def make(ms: float = 14.0, **over: Any) -> Trace:
    kw: dict[str, Any] = {
        "origin": "eval",
        "build_id": B,
        "config_hash": "h",
        "query": "q é",
        "vector": VectorStage(
            hits=(Hit(chunk=C1, rank=1, score=0.1 + 0.2), Hit(chunk=C2, rank=2, score=0.5)),
            ms=ms,
        ),
        "context": ContextStage(chunks=(C2, C1), history_turns=0, dropped_turns=0, tokens=10),
    }
    kw.update(over)
    return Trace(**kw)


def golden_trace() -> Trace:
    return Trace(
        origin="eval",
        build_id=B,
        config_hash="h",
        query="q é",
        vector=VectorStage(hits=(Hit(chunk=C1, rank=1, score=0.5),), ms=2.5),
        context=ContextStage(chunks=(C1,), history_turns=1, dropped_turns=0, tokens=7),
    )


# Hand-written: keys sorted, no whitespace, non-ASCII unescaped, None -> null.
GOLDEN = (
    '{"build_id":"00000000-0000-7000-8000-0000000000b1","config_hash":"h","origin":"eval",'
    '"query":"q é","rewritten_query":null,"schema_version":1,'
    '"stages":{"context":{"chunks":["' + CID1 + '"],"dropped_turns":0,"history_turns":1,'
    '"tokens":7},"vector":{"hits":[{"chunk":"' + CID1 + '","rank":1,"score":0.5}],"ms":2.5}}}'
)
# Same document with every timing key removed (the `ms` of the vector stage).
GOLDEN_DET = GOLDEN.replace(',"ms":2.5', "")


def test_golden_canonical_bytes() -> None:
    assert golden_trace().to_canonical_bytes() == GOLDEN.encode("utf-8")


def test_golden_det_hash_is_hash_of_projection() -> None:
    assert GOLDEN_DET != GOLDEN
    assert golden_trace().det_hash() == sha256_hex(GOLDEN_DET.encode("utf-8"))


def test_trace_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        make().query = "x"  # type: ignore[misc]


def test_schema_version_present() -> None:
    assert make().schema_version == TRACE_SCHEMA_VERSION == 1
    assert make().to_json()["schema_version"] == 1


def test_json_round_trip_is_lossless_and_stable() -> None:
    t = make()
    again = Trace.from_json(t.to_json())
    assert again == t
    assert again.to_canonical_bytes() == t.to_canonical_bytes()


@pytest.mark.parametrize(
    "score",
    [0.1 + 0.2, 1e-9, 1 / 3, 123456789.123456789, 5e-324, 1.7976931348623157e308, -0.0, 0.0],
)
def test_floats_survive_text_round_trip(score: float) -> None:
    # The same path JSONB takes: serialise to text, parse back.
    t = make(vector=VectorStage(hits=(Hit(chunk=C1, rank=1, score=score),), ms=0.1 + 0.2))
    parsed = json.loads(t.to_canonical_bytes().decode("utf-8"))
    assert Trace.from_json(parsed) == t


def test_key_order_does_not_change_bytes() -> None:
    doc = make().to_json()
    shuffled = dict(reversed(list(doc.items())))
    assert canonical_json(doc) == canonical_json(shuffled)


def test_absent_stages_round_trip_as_absent() -> None:
    t = make(vector=None, context=None)
    assert t.to_json()["stages"] == {}
    assert Trace.from_json(t.to_json()) == t


def test_canonical_json_unicode_not_escaped() -> None:
    assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'.encode()


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_nan_inf_rejected(bad: float) -> None:
    with pytest.raises(ValueError):
        Hit(chunk=C1, rank=1, score=bad)
    with pytest.raises(ValueError):
        VectorStage(hits=(), ms=bad)
    with pytest.raises(ValueError):
        canonical_json({"x": bad})


@pytest.mark.parametrize("text", ["a\x00b", "lone \ud800 surrogate"])
def test_unstorable_text_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        make(query=text)
    with pytest.raises(ValueError):
        make(rewritten_query=text)


def test_unknown_optional_keys_are_tolerated() -> None:
    doc = make().to_json()
    doc["stages"]["vector"]["future_key"] = 1
    doc["stages"]["future_stage"] = {"hits": [], "ms": 1}
    assert Trace.from_json(doc) == make()


def test_unknown_schema_version_fails_loudly() -> None:
    doc = make().to_json()
    doc["schema_version"] = 2
    with pytest.raises(UnknownTraceVersionError):
        Trace.from_json(doc)


def test_det_hash_ignores_timings_only() -> None:
    assert make(ms=1.0).det_hash() == make(ms=999.0).det_hash()


def test_det_hash_differs_on_query_order_or_score() -> None:
    base = make().det_hash()
    assert base != make(query="other").det_hash()
    swapped = VectorStage(
        hits=(Hit(chunk=C2, rank=1, score=0.5), Hit(chunk=C1, rank=2, score=0.1 + 0.2)), ms=14.0
    )
    assert base != make(vector=swapped).det_hash()
    rescored = VectorStage(
        hits=(Hit(chunk=C1, rank=1, score=0.31), Hit(chunk=C2, rank=2, score=0.5)), ms=14.0
    )
    assert base != make(vector=rescored).det_hash()


def test_deterministic_view_drops_all_volatile_keys() -> None:
    src = {
        "a": {
            "ms": 1,
            "total_ms": 2,
            "first_token_ms": 3,
            "done_at": 4,
            "llm_call": 412,
            "keep": [{"ms": 5, "x": 6, "llm_call": 7}],
        },
        "created_at": "t",
    }
    assert deterministic_view(src) == {"a": {"keep": [{"x": 6}]}}


def test_deterministic_view_keeps_non_volatile_lookalikes() -> None:
    src = {"tokens": 1, "mss": 2, "at": 3, "chat": 4, "ms_total": 5}
    assert deterministic_view(src) == src


@pytest.mark.parametrize("bad", [{"origin": "x"}, {"config_hash": ""}])
def test_invalid_fields(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        make(**bad)


def test_negative_zero_is_normalised_before_hashing() -> None:
    def with_score(score: float) -> Trace:
        return make(vector=VectorStage(hits=(Hit(chunk=C1, rank=1, score=score),), ms=1.0))

    assert with_score(-0.0).det_hash() == with_score(0.0).det_hash()
    assert with_score(-0.0).to_canonical_bytes() == with_score(0.0).to_canonical_bytes()
    assert b'"score":0}' in with_score(-0.0).to_canonical_bytes()


def test_large_float_equals_its_int_spelling_after_load() -> None:
    # JSONB returns 1e+20 as the integer 100000000000000000000; loading must restore a float.
    doc = make(vector=VectorStage(hits=(Hit(chunk=C1, rank=1, score=1e20),), ms=1.0)).to_json()
    doc["stages"]["vector"]["hits"][0]["score"] = 100000000000000000000
    loaded = Trace.from_json(doc)
    assert loaded.vector is not None
    score = loaded.vector.hits[0].score
    assert isinstance(score, float) and score == 1e20


def test_pipeline_config_hash_is_prefixed_and_key_order_independent() -> None:
    body = {"k": 5, "name": "x"}
    expected = sha256_hex(b'{"body":{"k":5,"name":"x"},"kind":"pipeline-config","v":1}')
    assert pipeline_config_hash(body) == expected
    assert pipeline_config_hash({"name": "x", "k": 5}) == expected
    assert pipeline_config_hash(body) != sha256_hex(canonical_json(body))


# --- QA bug hunt (#45): each test below is expected to FAIL until the defect is fixed ---


def test_int_and_float_score_hash_identically() -> None:
    def t(s: float) -> Trace:
        return make(vector=VectorStage(hits=(Hit(chunk=C1, rank=1, score=s),), ms=1.0))

    assert t(1).det_hash() == t(1.0).det_hash()  # type: ignore[arg-type]


@pytest.mark.parametrize("query", ["a\x00b", "lone\ud800surrogate"])
def test_unstorable_query_rejected_at_construction(query: str) -> None:
    # NUL is rejected by Postgres text/jsonb; a lone surrogate cannot be UTF-8 encoded.
    with pytest.raises(ValueError):
        make(query=query)


def test_canonical_json_negative_zero_equals_zero() -> None:
    # JSONB stores -0.0 as 0.0, so params/config hashes must not see the sign.
    assert canonical_json({"w": -0.0}) == canonical_json({"w": 0.0})
    assert pipeline_config_hash({"w": {"x": -0.0}}) == pipeline_config_hash({"w": {"x": 0.0}})


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_nonfinite_ms_rejected_at_construction(bad: float) -> None:
    with pytest.raises(ValueError):
        VectorStage(hits=(), ms=bad)


def test_rewrite_stage_and_dropped_ids_roundtrip_and_ignore_latency_in_det_hash() -> None:
    from evidencerag.domain.trace import RewriteStage

    def mk(ms: float) -> Trace:
        return Trace(
            origin="chat", build_id=IndexBuildId(UUID(int=9)), config_hash="h", query="q2",
            rewritten_query="q1 q2",
            rewrite=RewriteStage(original="q2", rewritten="q1 q2", latency_ms=ms),
            context=ContextStage(chunks=(), history_turns=1, dropped_turns=2, tokens=0,
                                 dropped_message_ids=("a", "b")),
        )  # fmt: skip

    t = mk(5.0)
    doc = t.to_json()
    assert doc["stages"]["rewrite"] == {
        "original": "q2", "rewritten": "q1 q2", "latency_ms": 5.0, "skipped": False,
        "fallback": False,
    }  # fmt: skip
    assert doc["stages"]["context"]["dropped_message_ids"] == ["a", "b"]
    assert Trace.from_json(doc) == t
    assert mk(5.0).det_hash() == mk(99.0).det_hash()


def test_verify_stage_language_round_trips_and_is_omitted_when_unset() -> None:
    from evidencerag.domain.trace import VerifyStage

    plain = make(verify=VerifyStage(verifier="nli", ms=1.0, claims=2))
    assert "language" not in plain.to_json()["stages"]["verify"]
    assert Trace.from_json(plain.to_json()) == plain
    routed = make(
        verify=VerifyStage(
            verifier="mnli", ms=1.0, claims=2, language="bn", context_languages=("bn", "en")
        )
    )
    stage = routed.to_json()["stages"]["verify"]
    assert (stage["language"], stage["context_languages"]) == ("bn", ["bn", "en"])
    assert Trace.from_json(json.loads(json.dumps(routed.to_json()))) == routed


def test_verify_stage_window_version_round_trips_and_is_omitted_when_unset() -> None:
    from evidencerag.domain.trace import VerifyStage

    old = make(verify=VerifyStage(verifier="mnli", ms=1.0, claims=1))
    assert "window_version" not in old.to_json()["stages"]["verify"]
    new = make(verify=VerifyStage(verifier="mnli", ms=1.0, claims=1, window_version=1))
    assert new.to_json()["stages"]["verify"]["window_version"] == 1
    assert Trace.from_json(new.to_json()) == new
