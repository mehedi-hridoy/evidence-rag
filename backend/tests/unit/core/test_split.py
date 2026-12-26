"""Tests for the deterministic dev/test split (EVAL-3). Pure, synthetic questions."""

import random

import pytest

from evidencerag.core.evaluation.split import Split, assign_splits, split_report
from evidencerag.domain.evidence import EvidenceQuote
from evidencerag.domain.ids import QuestionId
from evidencerag.domain.question import Question, QuestionType


def make_question(qid: str, qtype: QuestionType) -> Question:
    unanswerable = qtype == QuestionType.UNANSWERABLE
    quotes = (EvidenceQuote(doc="a.md", text="x"), EvidenceQuote(doc="b.md", text="y"))
    return Question(
        id=QuestionId(qid),
        text="q?",
        type=qtype,
        paraphrased=False,
        answerable=not unanswerable,
        reference_answer="" if unanswerable else "a",
        evidence=() if unanswerable else quotes,
    )


def synthetic(n_per_type: int) -> list[Question]:
    return [make_question(f"{t.value}-{i:04d}", t) for t in QuestionType for i in range(n_per_type)]


# sha256("evidencerag-split-v1|<id>")[:8] hex -> u = value / 2**64:
#   a 5cb8949ebc8c3836 -> 0.3622    b eb8bf49ae5352c78 -> 0.9201
#   c 3dddf188dc335e3d -> 0.2417    d ab98dd7e312dff13 -> 0.6703
#   e fd9d98a48298d2d3 -> 0.9907
# Ranked: c, a, d, b, e. n=5 -> k=(6*5+5)//10=3 -> dev {c, a, d}, test {b, e}.
def test_pinned_assignments() -> None:
    qs = [make_question(i, QuestionType.DIRECT) for i in "abcde"]
    got = assign_splits(qs)
    assert got == {
        QuestionId("a"): Split.DEV,
        QuestionId("b"): Split.TEST,
        QuestionId("c"): Split.DEV,
        QuestionId("d"): Split.DEV,
        QuestionId("e"): Split.TEST,
    }


@pytest.mark.parametrize("n", range(31))
def test_exact_dev_count(n: int) -> None:
    got = assign_splits(synthetic(n))
    assert sum(s == Split.DEV for s in got.values()) == 4 * ((6 * n + 5) // 10)
    report = split_report(synthetic(n))
    for qtype in QuestionType:
        assert report[qtype][Split.DEV] == (6 * n + 5) // 10
        assert report[qtype][Split.TEST] == n - (6 * n + 5) // 10


def test_input_order_irrelevant() -> None:
    qs = synthetic(25)
    shuffled = qs[:]
    random.Random(0).shuffle(shuffled)
    assert assign_splits(qs) == assign_splits(shuffled)


def test_adding_one_question_moves_at_most_one_existing() -> None:
    base = synthetic(20)
    before = assign_splits(base)
    for qtype in QuestionType:
        after = assign_splits([*base, make_question("zz-new", qtype)])
        changed = [i for i, s in before.items() if after[i] != s]
        assert len(changed) <= 1
        for qid in changed:
            assert qid.startswith(qtype.value)


def test_changing_type_leaves_other_types_unchanged() -> None:
    base = synthetic(20)
    before = assign_splits(base)
    moved = base[0]  # a direct question, relabelled to condition
    relabelled = [make_question(moved.id, QuestionType.CONDITION), *base[1:]]
    after = assign_splits(relabelled)
    for q in base:
        if q.type in (QuestionType.MULTI_PASSAGE, QuestionType.UNANSWERABLE):
            assert after[q.id] == before[q.id]


def test_duplicate_ids_raise() -> None:
    qs = [make_question("x", QuestionType.DIRECT), make_question("x", QuestionType.CONDITION)]
    with pytest.raises(ValueError, match="duplicate"):
        assign_splits(qs)


def test_report_counts_and_empty() -> None:
    assert all(v == {Split.DEV: 0, Split.TEST: 0} for v in split_report([]).values())
    qs = [make_question(i, QuestionType.DIRECT) for i in "abcde"]
    report = split_report(qs)
    assert report[QuestionType.DIRECT] == {Split.DEV: 3, Split.TEST: 2}
    assert report[QuestionType.CONDITION] == {Split.DEV: 0, Split.TEST: 0}
