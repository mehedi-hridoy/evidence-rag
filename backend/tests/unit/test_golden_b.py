"""Corpus B (English + Bangla Wikipedia, ING-7) and golden set B v1: parse, pins, quotes."""

import hashlib
import unicodedata
from collections import Counter
from pathlib import Path

import pytest

from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.parsers import markdown
from evidencerag.domain.question import QuestionType

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "corpus" / "bangladesh-wiki"
MANIFEST = ROOT / "docs" / "corpus" / "bangladesh-wiki-manifest.tsv"
GOLDEN = ROOT / "golden" / "bangladesh-wiki" / "v1.jsonl"
ABSTAIN = "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।"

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
    assert Counter(q.language for q in qs)["bn"] > Counter(q.language for q in qs)["en"]
    for q in qs:
        if q.type == QuestionType.UNANSWERABLE:
            assert q.reference_answer == ""
        else:
            assert q.reference_answer.strip()
