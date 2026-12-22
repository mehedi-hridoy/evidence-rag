"""Corpus B (English + Bangla Wikipedia, ING-7) and golden set B v1: parse, pins, quotes."""

import hashlib
import unicodedata
from collections import Counter
from pathlib import Path

import pytest

from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.parsers import markdown
from evidencerag.core.evaluation.split import Split, assign_splits
from evidencerag.domain.question import QuestionType

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "corpus" / "bangladesh-wiki"
MANIFEST = ROOT / "docs" / "corpus" / "bangladesh-wiki-manifest.tsv"
GOLDEN = ROOT / "golden" / "bangladesh-wiki" / "v1.jsonl"
ABSTAIN = "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।"
# Golden B v1 is frozen (ADR-0043 section 6): runs record this hash. Any change needs a new
# pin here and a README update, or a new version.
V1_SHA256 = "57eb01818a8f1b7e015d6e5f61ebb6b6f13c5915a0048b8ee025ddceea6cb93b"

pytestmark = pytest.mark.skipif(not CORPUS.exists(), reason="corpus B not present")


def _files() -> list[Path]:
    return sorted(CORPUS.rglob("*.md"))


def test_manifest_matches_the_files() -> None:
    want = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        rel, size, sha = line.split("\t")
        want[rel] = (int(size), sha)
    have = {
        p.relative_to(CORPUS).as_posix(): (
            len(p.read_bytes()),
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in _files()
    }
    assert have == want


def test_every_file_parses_and_is_nfc() -> None:
    files = _files()
    assert 30 <= len(files) <= 60
    for p in files:
        doc = markdown.parse(p.read_bytes())  # raises on legacy Bijoy text or invalid UTF-8
        assert unicodedata.is_normalized("NFC", doc.text), p
        assert doc.text.strip(), p


def test_the_two_languages_are_paired() -> None:
    en = {p.name for p in (CORPUS / "en").glob("*.md")}
    bn = {p.name for p in (CORPUS / "bn").glob("*.md")}
    assert en == bn
    bangla = sum(
        "ঀ" <= c <= "৿" for p in (CORPUS / "bn").glob("*.md") for c in p.read_text("utf-8")
    )
    assert bangla > 100_000


@pytest.mark.skipif(not GOLDEN.exists(), reason="golden B not frozen")
def test_golden_b_loads_and_every_quote_resolves() -> None:
    g = load_golden(GOLDEN)
    qs = g.questions
    assert len(qs) >= 30
    assert {(q.drafted_by, q.edited) for q in qs} == {("agent", False)}
    assert all(q.language in ("en", "bn") and q.register for q in qs)
    for q in qs:
        assert q.answerable == (q.type != QuestionType.UNANSWERABLE)
        assert bool(q.evidence) == q.answerable
        for e in q.evidence:
            assert e.text in (CORPUS / e.doc).read_text(encoding="utf-8"), (q.id, e.doc)
    assert sum(q.type == QuestionType.UNANSWERABLE for q in qs) >= 8
    assert sum(q.register != "standard" for q in qs) >= 6
    langs = Counter(q.language for q in qs)
    assert min(langs.values()) / len(qs) >= 0.4  # both languages carry real weight
    for q in qs:
        if q.type == QuestionType.UNANSWERABLE:
            assert q.reference_answer == ""
        else:
            assert q.reference_answer.strip()


def _ev_langs(q) -> set[str]:  # type: ignore[no-untyped-def]
    return {e.doc.split("/")[0] for e in q.evidence}


@pytest.mark.skipif(not GOLDEN.exists(), reason="golden B not frozen")
def test_golden_b_v1_is_pinned_and_split_counts_are_exact() -> None:
    g = load_golden(GOLDEN)
    assert g.sha256 == V1_SHA256
    qs = g.questions
    assert len(qs) == 86
    assert Counter(q.type for q in qs) == {
        QuestionType.DIRECT: 61,
        QuestionType.MULTI_PASSAGE: 7,
        QuestionType.CONDITION: 6,
        QuestionType.UNANSWERABLE: 12,
    }
    a = assign_splits(qs)
    assert a == assign_splits(tuple(reversed(qs)))  # independent of order
    assert Counter(q.type for q in qs if a[q.id] == Split.DEV) == {
        QuestionType.DIRECT: 37,
        QuestionType.MULTI_PASSAGE: 4,
        QuestionType.CONDITION: 4,
        QuestionType.UNANSWERABLE: 7,
    }
    assert Counter(q.type for q in qs if a[q.id] == Split.TEST) == {
        QuestionType.DIRECT: 24,
        QuestionType.MULTI_PASSAGE: 3,
        QuestionType.CONDITION: 2,
        QuestionType.UNANSWERABLE: 5,
    }


@pytest.mark.skipif(not GOLDEN.exists(), reason="golden B not frozen")
def test_golden_b_meets_the_paraphrase_and_type_floors() -> None:
    qs = load_golden(GOLDEN).questions
    para = [q for q in qs if q.paraphrased]
    assert len(para) >= 12  # EVAL-2
    assert len(para) / len(qs) >= 0.20
    assert sum(_ev_langs(q) == {q.language} for q in para) >= 8  # same-language rewrites
    kinds = Counter(q.type for q in qs)
    assert kinds[QuestionType.CONDITION] >= 5
    assert kinds[QuestionType.MULTI_PASSAGE] >= 5


@pytest.mark.skipif(not GOLDEN.exists(), reason="golden B not frozen")
def test_golden_b_cross_language_items_are_only_answerable_in_the_other_language() -> None:
    qs = load_golden(GOLDEN).questions
    only_other = [q for q in qs if q.evidence and q.language not in _ev_langs(q)]
    assert Counter(q.language for q in only_other) == {"en": 9, "bn": 8}
    # The freeze script checks the recorded absence terms; here the bare floor per direction.
    assert all(n >= 6 for n in Counter(q.language for q in only_other).values())


@pytest.mark.skipif(not GOLDEN.exists(), reason="golden B not frozen")
def test_golden_b_has_near_miss_unanswerables() -> None:
    qs = load_golden(GOLDEN).questions
    unans = [q for q in qs if q.type == QuestionType.UNANSWERABLE]
    trivia = {"gb-042", "gb-044", "gb-051"}  # the rest are near misses (freeze script enforces)
    assert len([q for q in unans if q.id not in trivia]) >= 6


def test_corpus_b_has_a_licence_notice() -> None:
    text = (CORPUS / "LICENSE").read_text(encoding="utf-8")
    assert "CC BY-SA 4.0" in text and "NOT covered by the MIT" in text
    assert "modified" in text.lower() and "docs/corpus/bangladesh-wiki.md" in text
