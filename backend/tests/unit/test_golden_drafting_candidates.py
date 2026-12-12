"""The agent-drafted candidate file (ADR-0023) stays loadable and its evidence verbatim."""

import json
import os
from pathlib import Path

import pytest

from evidencerag.adapters.golden import load_golden
from evidencerag.domain.question import QuestionType

ROOT = Path(__file__).resolve().parents[3]
CANDIDATES = ROOT / "golden" / "fastapi" / "drafting" / "candidates.jsonl"
CORPUS = Path(os.environ.get("EVIDENCERAG_CORPUS_A", ROOT / "corpus" / "fastapi"))

pytestmark = pytest.mark.skipif(not CANDIDATES.exists(), reason="no drafting candidates file")


def test_candidates_load_as_agent_drafted_and_unedited() -> None:
    # The loader ignores the drafting-only keys (source_file, section, issue, needs_user_rewrite).
    questions = load_golden(CANDIDATES).questions
    assert len(questions) >= 60
    assert {(q.drafted_by, q.edited) for q in questions} == {("agent", False)}
    assert all(q.type != QuestionType.UNANSWERABLE for q in questions)


def test_every_paraphrased_candidate_is_flagged_for_user_rewrite() -> None:
    rows = [json.loads(line) for line in CANDIDATES.read_text(encoding="utf-8").splitlines()]
    assert all(r["needs_user_rewrite"] == r["paraphrased"] for r in rows)
    assert all(r["source_file"] for r in rows)


@pytest.mark.skipif(not CORPUS.exists(), reason="corpus/fastapi not fetched (git-ignored)")
def test_every_evidence_quote_is_verbatim_in_its_document() -> None:
    for q in load_golden(CANDIDATES).questions:
        for e in q.evidence:
            text = (CORPUS / e.doc).read_text(encoding="utf-8")
            assert e.text in text, (q.id, e.doc, e.text[:60])
