"""Answer metrics (#139): hand-worked values."""

from dataclasses import dataclass

import pytest

from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.core.evaluation.strata import StratumItem
from evidencerag.domain.answer import ABSTAIN_PHRASE, ABSTAIN_PHRASES, is_abstention


def test_is_abstention_is_the_domain_function() -> None:
    assert am.is_abstention is is_abstention
    assert is_abstention(f"{ABSTAIN_PHRASE} [c1]")
    assert is_abstention(ABSTAIN_PHRASES["bn"])
    assert not is_abstention(f"{ABSTAIN_PHRASE} But the policy says 30 days.")


def test_abstention_pr_on_answerable_and_unanswerable_fixture() -> None:
    # (answerable, abstained). Unanswerable: 2 abstain (tp), 2 answer (fn).
    # Answerable: 1 abstains (fp), 2 answer.
    # precision = tp / (tp + fp) = 2 / 3; recall = tp / (tp + fn) = 2 / 4 = 0.5
    rows = [
        (False, True),
        (False, True),
        (False, False),
        (False, False),
        (True, True),
        (True, False),
        (True, False),
    ]
    pr = am.abstention_pr(rows)
    assert (pr.tp, pr.fp, pr.fn) == (2, 1, 2)
    assert (pr.n_unanswerable, pr.n_answerable, pr.n) == (4, 3, 7)
    assert pr.n_abstained == 3  # tp 2 + fp 1
    assert pr.precision == pytest.approx(2 / 3)
    assert pr.recall == pytest.approx(0.5)


def test_abstention_pr_without_unanswerable_questions() -> None:
    # No unanswerable question: recall undefined (None), every abstention is a false positive.
    pr = am.abstention_pr([(True, True), (True, False)])
    assert (pr.tp, pr.fp, pr.fn, pr.n_unanswerable) == (0, 1, 0, 0)
    assert pr.precision == 0.0
    assert pr.recall is None


def test_abstention_pr_without_abstentions() -> None:
    # Nothing abstained: precision undefined (None), recall 0 of 2.
    pr = am.abstention_pr([(False, False), (False, False), (True, False)])
    assert (pr.tp, pr.fp, pr.fn) == (0, 0, 2)
    assert pr.precision is None
    assert pr.recall == 0.0


def test_abstention_pr_empty() -> None:
    pr = am.abstention_pr([])
    assert (pr.n, pr.precision, pr.recall) == (0, None, None)


def test_claim_counts() -> None:
    verdicts = [
        {"verdict": "supported"},
        {"verdict": "supported"},
        {"verdict": "unsupported"},
        {"verdict": "uncited"},
    ]
    assert am.claim_counts(verdicts) == {
        "total": 4,
        "supported": 2,
        "misattributed": 0,
        "unsupported": 1,
        "uncited": 1,
    }
    assert am.claim_counts([])["total"] == 0
    with pytest.raises(ValueError, match="unknown verdict"):
        am.claim_counts([{"verdict": "maybe"}])


@pytest.mark.parametrize(
    ("text", "n_context", "expected"),
    [
        ("No markers here.", 3, (0, 0)),
        ("One [c1]. Two [c2].", 2, (2, 0)),
        ("Same sentence [c1] [c1].", 2, (1, 0)),  # deduplicated per sentence
        ("Same marker in two sentences [c1]. Again [c1].", 2, (2, 0)),
        ("Out of range [c4].", 3, (1, 1)),
        ("Zero is never a chunk [c0].", 3, (1, 1)),
        ("Grouped [c1, c3][c9].", 3, (3, 1)),
        ("Cited with no context [c1].", 0, (1, 1)),
    ],
)
def test_citation_counts(text: str, n_context: int, expected: tuple[int, int]) -> None:
    assert am.citation_counts(text, n_context) == expected


def test_trace_values_with_verdicts() -> None:
    v = am.trace_answer_values(
        text="A [c1]. B [c9].",
        n_context=2,
        verify_present=True,
        verify_error=None,
        verdicts=[{"verdict": "supported"}, {"verdict": "unsupported"}],
    )
    assert v == {
        "abstained": 0.0,
        "verify_parse_error": 0.0,
        "citations": 2.0,
        "citations_unresolved": 1.0,
        "claims_total": 2.0,
        "claims_supported": 1.0,
        "claims_misattributed": 0.0,
        "claims_unsupported": 1.0,
        "claims_uncited": 0.0,
    }
    assert set(v) == set(am.ANSWER_METRICS)


def test_trace_values_abstention_has_zero_claims() -> None:
    v = am.trace_answer_values(
        text=ABSTAIN_PHRASE, n_context=2, verify_present=True, verify_error=None, verdicts=[]
    )
    assert v["abstained"] == 1.0
    assert v["claims_total"] == 0.0


def test_trace_values_null_claims_without_verify_or_on_error() -> None:
    none = am.trace_answer_values(
        text="A.", n_context=1, verify_present=False, verify_error=None, verdicts=None
    )
    assert none["claims_total"] is None and none["claims_supported"] is None
    assert none["verify_parse_error"] is None  # no verify stage: not a silent 0
    err = am.trace_answer_values(
        text="A.", n_context=1, verify_present=True, verify_error="parse_error", verdicts=None
    )
    assert err["claims_total"] is None
    assert err["verify_parse_error"] == 1.0
    other = am.trace_answer_values(
        text="A.",
        n_context=1,
        verify_present=True,
        verify_error="unsupported_language",
        verdicts=None,
    )
    assert other["claims_total"] is None and other["verify_parse_error"] is None


def test_direction_map_covers_only_comparable_metrics() -> None:
    d = am.ANSWER_METRIC_DIRECTION
    assert set(d) <= set(am.ANSWER_METRICS)
    for no_direction in (am.ABSTAINED, am.CLAIMS_TOTAL, am.CITATIONS):
        assert no_direction not in d
    assert d["claims_supported"] == "higher"
    for lower in ("claims_unsupported", "claims_misattributed", "claims_uncited"):
        assert d[lower] == "lower"
    assert d[am.CITATIONS_UNRESOLVED] == d[am.VERIFY_PARSE_ERROR] == "lower"
    assert set(d) >= am.BINARY_ANSWER_METRICS


@dataclass(frozen=True)
class Item:
    question_id: str
    answerable: bool | None
    values: dict[str, float | None]
    finish_reason: str | None = None


def scored(qid: str, answerable: bool, abstained: int, total: int, supported: int) -> Item:
    values: dict[str, float | None] = {
        "abstained": abstained,
        "claims_total": total,
        "claims_supported": supported,
        "verify_parse_error": 0,
    }
    return Item(qid, answerable, values)


def labels(language: str | None, register: str | None) -> StratumItem:
    return StratumItem(
        query_language=language, register=register, evidence_language=None, values={}
    )


def test_answer_splits_cells_unlabelled_and_zero_denominators() -> None:
    # en: q1 (3 of 4 supported), q2 unanswerable abstaining (tp): P 1/1, R 1/1, micro 3/4.
    # bn: q3 only, answerable and abstaining with no claims: P 0/1, R undefined, micro undefined.
    # q4 failed (not scored): counted in n_questions only. q5 has no language; q6 is scored but
    # has no label row at all. Both are unlabelled for language, q6 also for register.
    items = [
        scored("q1", True, 0, 4, 3),
        scored("q2", False, 1, 0, 0),
        scored("q3", True, 1, 0, 0),
        scored("q5", True, 0, 1, 1),
        scored("q6", True, 0, 1, 1),
    ]
    strata = {
        "q1": labels("en", "standard"),
        "q2": labels("en", "standard"),
        "q3": labels("bn", "dialect"),
        "q4": labels("bn", "standard"),
        "q5": labels(None, "standard"),
    }
    out = am.answer_splits(items, strata)
    assert out is not None
    assert (out["unlabelled_query_language"], out["unlabelled_register"]) == (2, 1)
    en, bn = out["by_query_language"]
    assert (en["language"], en["n_questions"], en["n_items"]) == ("en", 2, 2)
    assert (en["abstention"]["precision"], en["abstention"]["recall"]) == (1.0, 1.0)
    assert en["verdicts"]["micro"]["supported"] == 0.75
    assert (bn["language"], bn["n_questions"], bn["n_items"]) == ("bn", 2, 1)
    assert (bn["abstention"]["precision"], bn["abstention"]["recall"]) == (0.0, None)
    assert bn["verdicts"]["micro"]["supported"] is None
    assert (en["abstention"]["n_abstained"], bn["abstention"]["n_abstained"]) == (1, 1)
    assert bn["verify_parse_error"] == {"rate": 0.0, "n": 1}

    standard, colloquial, dialect = out["by_register"]
    assert (standard["n_questions"], standard["n_items"]) == (4, 3)
    assert (colloquial["register"], colloquial["n_questions"], colloquial["n_items"]) == (
        "colloquial",
        0,
        0,
    )
    assert colloquial["abstention"]["precision"] is None
    assert colloquial["abstention"]["recall"] is None
    assert colloquial["verify_parse_error"] == {"rate": None, "n": 0}
    assert dialect["n_items"] == 1


def test_answer_splits_is_none_without_strata() -> None:
    assert am.answer_splits([scored("q1", True, 0, 1, 1)], {"q1": labels(None, None)}) is None
    assert am.answer_splits([], {}) is None
