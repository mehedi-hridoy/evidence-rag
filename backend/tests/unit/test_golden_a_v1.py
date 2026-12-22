"""Golden set A v1 is frozen: shape, provenance, split counts and resolvable evidence."""

import os
from collections import Counter
from pathlib import Path

import pytest

from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.parsers import markdown
from evidencerag.core.evaluation.resolve import resolve
from evidencerag.core.evaluation.split import Split, assign_splits
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.question import QuestionType

ROOT = Path(__file__).resolve().parents[3]
V1 = ROOT / "golden" / "fastapi" / "v1.jsonl"
CORPUS = Path(os.environ.get("EVIDENCERAG_CORPUS_A", ROOT / "corpus" / "fastapi"))

pytestmark = pytest.mark.skipif(not V1.exists(), reason="golden v1 not frozen")


def test_v1_meets_the_evaluation_strata() -> None:
    qs = load_golden(V1).questions
    types = Counter(q.type for q in qs)
    assert len(qs) == 60
    assert types[QuestionType.UNANSWERABLE] >= 9  # at least 15%
    assert sum(q.paraphrased for q in qs) >= 12  # at least 20%
    assert {QuestionType.DIRECT, QuestionType.MULTI_PASSAGE, QuestionType.CONDITION} <= set(types)
    assert all(q.answerable == (q.type != QuestionType.UNANSWERABLE) for q in qs)
    assert all(len(q.evidence) >= 2 for q in qs if q.type == QuestionType.MULTI_PASSAGE)
    assert all(not q.evidence for q in qs if not q.answerable)


def test_v1_hash_is_pinned() -> None:
    # Any edit is a new version (EVAL-4): bump v2 instead of changing this.
    assert load_golden(V1).sha256 == (
        "d31713637a64b386ef32716583bce1142ceaa276e5033587b73ef6262a5bc77a"
    )


def test_v1_provenance_is_honestly_agent() -> None:
    assert {q.drafted_by for q in load_golden(V1).questions} == {"agent"}


def test_v1_split_is_exact_per_type_and_order_independent() -> None:
    qs = load_golden(V1).questions
    a = assign_splits(qs)
    assert a == assign_splits(tuple(reversed(qs)))
    dev = Counter(q.type for q in qs if a[q.id] == Split.DEV)
    assert dev == {
        QuestionType.DIRECT: 17,
        QuestionType.MULTI_PASSAGE: 5,
        QuestionType.CONDITION: 7,
        QuestionType.UNANSWERABLE: 6,
    }


@pytest.mark.skipif(not CORPUS.exists(), reason="corpus/fastapi not fetched (git-ignored)")
def test_v1_every_evidence_quote_resolves_to_exactly_one_span() -> None:
    parsed: dict[str, str] = {}
    for q in load_golden(V1).questions:
        for e in q.evidence:
            if e.doc not in parsed:
                parsed[e.doc] = markdown.parse((CORPUS / e.doc).read_bytes()).text
            span = resolve(e, parsed[e.doc], document_id=DocumentId(e.doc), question_id=q.id)
            assert parsed[e.doc][span.start : span.end].split() == e.text.split()
