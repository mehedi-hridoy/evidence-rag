"""Answer-run trace fields (ADR-0040 §4): round trip, and old hashes stay valid."""

from uuid import uuid4

from evidencerag.domain.ids import ChunkId, IndexBuildId
from evidencerag.domain.trace import GenerateStage, Trace, VerifyStage
from evidencerag.domain.verification import Verdict

BUILD = IndexBuildId(uuid4())


def _trace(**kw: object) -> Trace:
    return Trace(
        origin="eval",
        build_id=BUILD,
        config_hash="h",
        query="q",
        **kw,  # type: ignore[arg-type]
    )


def test_new_fields_round_trip_and_ms_does_not_change_det_hash() -> None:
    cid = ChunkId(uuid4())
    gen = GenerateStage(
        model="m", finish_reason="stop", output_chars=3, first_token_ms=1.0, total_ms=2.0,
        prompt_hash="p", text="abc",
    )  # fmt: skip
    verdict = Verdict(sentence_idx=0, verdict="supported", chunk_id=cid, score=0.75, start=0, end=3)

    def ver(ms: float) -> VerifyStage:
        return VerifyStage(
            verifier="nli", ms=ms, claims=1, thresholds=(("supported", 0.5),), prompt_version=1,
            verdicts=(verdict,),
        )  # fmt: skip

    a, b = _trace(generate=gen, verify=ver(1.0)), _trace(generate=gen, verify=ver(900.0))
    assert a.det_hash() == b.det_hash()
    back = Trace.from_columns(
        origin="eval", build_id=a.build_id, config_hash="h", query="q", rewritten_query=None,
        stages=a.stages_to_json(), schema_version=a.schema_version,
    )  # fmt: skip
    assert back.generate == gen and back.verify == ver(1.0)


def test_unset_fields_are_not_emitted() -> None:
    gen = GenerateStage(
        model="m", finish_reason="stop", output_chars=0, first_token_ms=None, total_ms=0
    )
    t = _trace(generate=gen, verify=VerifyStage(verifier="fake", ms=0, claims=0))
    stages = t.stages_to_json()
    assert set(stages["generate"]) == {
        "model",
        "finish_reason",
        "output_chars",
        "first_token_ms",
        "total_ms",
    }
    assert set(stages["verify"]) == {"verifier", "ms", "claims", "model", "revision"}


def test_llm_verdicts_have_no_score_key_but_nli_verdicts_do() -> None:
    v = Verdict(sentence_idx=0, verdict="uncited", start=0, end=1)

    def stage(name: str) -> dict[str, object]:
        t = _trace(verify=VerifyStage(verifier=name, ms=0, claims=1, verdicts=(v,)))
        return t.stages_to_json()["verify"]["verdicts"][0]  # type: ignore[no-any-return]

    assert "score" not in stage("llm")
    assert stage("nli")["score"] == 0.0
