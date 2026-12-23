"""Verdict logic over an injected scorer. Expected values are hand-worked."""

from uuid import UUID

from evidencerag.core.verification import (
    Thresholds,
    apply_verdicts,
    build_claims,
    verdict_json,
    verify_claims,
)
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.verification import Claim

A, B, C = (ChunkId(UUID(int=i)) for i in (1, 2, 3))
TEXTS = {A: "alpha passage", B: "beta passage", C: "gamma passage"}


def entail(premise: str, hypothesis: str) -> float:
    """1.0 when the premise's first word appears in the claim, else 0.1."""
    return 1.0 if premise.split()[0] in hypothesis else 0.1


def _claim(text: str, cited: tuple[ChunkId, ...], markers: int | None = None) -> Claim:
    return Claim(
        sentence_idx=0,
        text=text,
        cited=cited,
        marker_count=len(cited) if markers is None else markers,
    )


def test_uncited_when_no_marker() -> None:
    [v] = verify_claims([_claim("alpha", (), 0)], TEXTS, entail)
    assert (v.verdict, v.chunk_id) == ("uncited", None)


def test_supported_by_cited_chunk() -> None:
    [v] = verify_claims([_claim("alpha is here", (A,))], TEXTS, entail)
    assert (v.verdict, v.chunk_id, v.score) == ("supported", A, 1.0)


def test_supported_picks_best_of_several_cited() -> None:
    scores = {"alpha passage": 0.6, "beta passage": 0.9}
    [v] = verify_claims([_claim("x", (A, B))], TEXTS, lambda p, h: scores[p])
    assert (v.verdict, v.chunk_id) == ("supported", B)


def test_misattributed_when_only_another_chunk_entails() -> None:
    # cites A (0.1 < 0.5) but C ("gamma") is in the claim: 1.0 >= 0.5
    [v] = verify_claims([_claim("gamma is here", (A,))], TEXTS, entail)
    assert (v.verdict, v.chunk_id) == ("misattributed", C)


def test_unsupported_when_no_chunk_entails() -> None:
    [v] = verify_claims([_claim("nothing matches", (A,))], TEXTS, entail)
    assert (v.verdict, v.chunk_id, v.score) == ("unsupported", None, 0.1)


def test_unresolved_marker_is_cited_but_never_supported() -> None:
    # marker [c9] matched no chunk: not uncited; the other chunk entails -> misattributed
    [v] = verify_claims([_claim("beta is here", (), 1)], TEXTS, entail)
    assert (v.verdict, v.chunk_id) == ("misattributed", B)


def test_threshold_is_inclusive_and_configurable() -> None:
    claim = _claim("x", (A,))
    assert verify_claims([claim], TEXTS, lambda p, h: 0.5)[0].verdict == "supported"
    strict = Thresholds(supported=0.51, misattributed=0.51)
    assert verify_claims([claim], TEXTS, lambda p, h: 0.5, strict)[0].verdict == "unsupported"


def test_supported_beats_misattributed_even_if_other_scores_higher() -> None:
    scores = {"alpha passage": 0.55, "beta passage": 0.99}
    [v] = verify_claims([_claim("x", (A,))], TEXTS, lambda p, h: scores.get(p, 0.0))
    assert (v.verdict, v.chunk_id) == ("supported", A)


def _chunk(n: int, text: str) -> ContextChunk:
    return ContextChunk(
        marker=f"c{n}",
        chunk_id=ChunkId(UUID(int=n)),
        document_id=DocumentId(UUID(int=100 + n)),
        filename="f.md",
        heading_path=(),
        start=0,
        end=len(text),
        token_count=1,
        rank=n,
        score=0.5,
        text=text,
    )


def test_build_claims_strips_markers_and_resolves() -> None:
    chunks = [_chunk(1, "alpha passage"), _chunk(2, "beta passage")]
    claims = build_claims("Alpha is here [c1]. Plain. Both [c1, c2][c9].", chunks)
    assert [(c.sentence_idx, c.text, c.cited, c.marker_count) for c in claims] == [
        (0, "Alpha is here.", (A,), 1),
        (1, "Plain.", (), 0),
        (2, "Both.", (A, B), 3),
    ]


def build_cites(text, chunks):  # type: ignore[no-untyped-def]
    from evidencerag.core.claims import parse_citations, resolve

    return resolve(parse_citations(text), chunks)


def test_abstain_sentence_is_not_a_claim() -> None:
    from evidencerag.domain.answer import ABSTAIN_PHRASE

    assert build_claims(ABSTAIN_PHRASE, []) == []
    claims = build_claims(f"{ABSTAIN_PHRASE} Other.", [])
    assert [(c.sentence_idx, c.text) for c in claims] == [(1, "Other.")]


def test_verdict_json() -> None:
    [v] = verify_claims([_claim("alpha", (A,))], TEXTS, entail)
    assert verdict_json(v) == {
        "sentence_idx": 0,
        "verdict": "supported",
        "chunk_id": str(A),
        "start": 0,
        "end": 0,
    }


def test_build_claims_records_sentence_spans() -> None:
    claims = build_claims("Aa [c1]. Bb.", [_chunk(1, "x")])
    assert [(c.start, c.end) for c in claims] == [(0, 8), (9, 12)]


def test_apply_verdicts_stamps_rows_and_adds_sentinel_for_uncited() -> None:
    chunks = [_chunk(1, "alpha passage")]
    text = "alpha is here [c1]. Plain."
    cites = build_cites(text, chunks)
    claims = build_claims(text, chunks)
    verdicts = verify_claims(claims, {A: "alpha passage"}, entail)
    out = apply_verdicts(cites, verdicts)
    assert [(c.sentence_idx, c.marker, c.chunk_id, c.verdict) for c in out] == [
        (0, "c1", A, "supported"),
        (1, "", None, "uncited"),
    ]
    assert (out[1].sentence_start, out[1].sentence_end) == (20, 26)


def test_bangla_abstain_sentence_is_not_a_claim() -> None:
    from evidencerag.domain.answer import ABSTAIN_PHRASES

    assert build_claims(ABSTAIN_PHRASES["bn"], []) == []
