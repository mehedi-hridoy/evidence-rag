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


def test_search_of_cited_chunks_stops_at_the_first_supporting_score() -> None:
    seen: list[str] = []

    def scorer(premise: str, hypothesis: str) -> float:
        seen.append(premise)
        return {"alpha passage": 0.6, "beta passage": 0.9}[premise]

    [v] = verify_claims([_claim("x", (A, B))], TEXTS, scorer)
    assert (v.verdict, v.chunk_id, seen) == ("supported", A, ["alpha passage"])


def test_best_of_several_cited_below_the_threshold() -> None:
    scores = {"alpha passage": 0.2, "beta passage": 0.4}
    [v] = verify_claims([_claim("x", (A, B))], TEXTS, lambda p, h: scores.get(p, 0.0))
    assert (v.verdict, v.score) == ("unsupported", 0.4)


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


# five sentences: two windows, "Leave is 22 days. ... " (1-3) and "Gamma three. ... " (3-5)
MIXED = "Leave is 22 days. Beta two. Gamma three. Delta four. Epsilon five."


def _window_scorer(scores: dict[str, float], seen: list[str]):  # type: ignore[no-untyped-def]
    def scorer(premise: str, hypothesis: str) -> float:
        seen.append(premise)
        return next((v for k, v in scores.items() if premise.startswith(k)), 0.0)

    return scorer


def test_a_window_supports_what_the_whole_chunk_does_not() -> None:
    seen: list[str] = []
    scores = {"Leave is 22 days. Beta two. Gamma three.": 0.98, MIXED: 0.06}
    [v] = verify_claims([_claim("22 days", (A,))], {A: MIXED}, _window_scorer(scores, seen))
    assert (v.verdict, v.chunk_id, v.score) == ("supported", A, 0.98)
    # the two likeliest sentences, then the likeliest window, then stop
    assert seen == ["Leave is 22 days.", "Beta two.", "Leave is 22 days. Beta two. Gamma three."]


def test_a_single_sentence_supports_what_its_window_does_not() -> None:
    seen: list[str] = []
    scores = {
        "Leave is 22 days.": 0.98,
        "Leave is 22 days. Beta two. Gamma three.": 0.78,
        MIXED: 0.06,
    }
    [v] = verify_claims([_claim("22 days", (A,))], {A: MIXED}, _window_scorer(scores, seen))
    assert (v.verdict, v.score) == ("supported", 0.98)
    assert seen == ["Leave is 22 days."]


def test_list_numbers_do_not_use_up_the_sentence_slots() -> None:
    seen: list[str] = []
    text = "1. Lock it.\n2. Label it.\nReport a loss within 2 hours."
    verify_claims([_claim("২ ঘণ্টার মধ্যে", (A,))], {A: text}, _window_scorer({}, seen))
    assert seen[0] == "Report a loss within 2 hours."
    assert "2." not in seen


def test_a_one_sentence_section_is_scored_once() -> None:
    seen: list[str] = []
    text = "## Leave\nLeave is 22 days."
    verify_claims([_claim("22 days", (A,))], {A: text}, _window_scorer({}, seen))
    assert seen == ["Leave is 22 days.", text]


def test_weak_window_score_does_not_count() -> None:
    # a window at 0.8 is over the 0.5 threshold but under WINDOW_MIN_SCORE (0.9)
    scores = {MIXED: 0.06, "Leave": 0.8}
    [v] = verify_claims([_claim("30 days", (A,))], {A: MIXED}, _window_scorer(scores, []))
    assert (v.verdict, v.score) == ("unsupported", 0.06)


def test_whole_chunk_alone_still_supports() -> None:
    [v] = verify_claims([_claim("x", (A,))], {A: MIXED}, _window_scorer({MIXED: 0.7}, []))
    assert (v.verdict, v.score) == ("supported", 0.7)


def test_windows_per_claim_are_capped_and_whole_chunks_always_scored() -> None:
    long = " ".join(f"S{i}." for i in range(41))  # 20 windows of three, stride two
    seen: list[str] = []
    verify_claims([_claim("x", (A,))], {A: long, B: long + " B."}, _window_scorer({}, seen))
    # cited: 2 sentences + 6 windows + the whole chunk; the other chunk: 2 + 4 + the whole chunk
    assert len(seen) == 16 and long in seen and long + " B." in seen


def test_comma_separated_citations_give_a_clean_claim() -> None:
    chunks = [_chunk(1, "x"), _chunk(2, "y")]
    [c] = build_claims("The war ended in 1971. [c1], [c2]", chunks)
    assert (c.text, c.cited, c.marker_count) == ("The war ended in 1971.", (A, B), 2)
