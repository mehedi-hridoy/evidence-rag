"""#146: optional language/register fields, v1 files unchanged, language/register split."""

from pathlib import Path
from typing import Any

import pytest
from run_fixtures import question, write_golden

from evidencerag.adapters.golden import GoldenFormatError, load_golden
from evidencerag.domain.canonical import sha256_hex
from evidencerag.domain.ids import QuestionId
from evidencerag.services.run_reports import split_by_language_register


def test_absent_fields_are_none_and_sha_is_the_file_bytes(tmp_path: Path) -> None:
    path = write_golden(tmp_path, [question("fa-001", "a")])
    g = load_golden(path)
    assert (g.questions[0].language, g.questions[0].register) == (None, None)
    assert g.sha256 == sha256_hex(path.read_bytes())


def test_fields_round_trip(tmp_path: Path) -> None:
    row = {**question("fa-001", "a"), "language": "bn", "register": "colloquial"}
    q = load_golden(write_golden(tmp_path, [row])).questions[0]
    assert (q.language, q.register) == ("bn", "colloquial")


@pytest.mark.parametrize(
    "extra",
    [{"language": "fr"}, {"language": 1}, {"register": "slang"}, {"register": ["standard"]}],
)
def test_bad_values_are_rejected(tmp_path: Path, extra: dict[str, Any]) -> None:
    with pytest.raises(GoldenFormatError, match="line 1"):
        load_golden(write_golden(tmp_path, [{**question("fa-001", "a"), **extra}]))


def test_split_is_none_for_v1_files(tmp_path: Path) -> None:
    g = load_golden(write_golden(tmp_path, [question("fa-001", "a")]))
    assert split_by_language_register(g.questions, {QuestionId("fa-001"): 1.0}) is None


def test_split_by_language_and_register_with_n(tmp_path: Path) -> None:
    rows = [
        {**question("q1", "a"), "language": "en", "register": "standard"},
        {**question("q2", "b"), "language": "en"},
        {**question("q3", "c"), "language": "bn", "register": "standard"},
        {**question("q4", "d"), "language": "bn", "register": "colloquial"},
    ]
    g = load_golden(write_golden(tmp_path, rows))
    values: dict[QuestionId, float | None] = {
        QuestionId("q1"): 1.0,
        QuestionId("q2"): 0.5,
        QuestionId("q3"): 0.0,
        QuestionId("q4"): None,
    }
    out = split_by_language_register(g.questions, values)
    assert out == {
        # en: (1.0 + 0.5) / 2 = 0.75; bn: only q3 has a value, mean 0.0, q4 counts in n_questions
        "by_language": [
            {"key": "bn", "n_questions": 2, "n": 1, "mean": 0.0},
            {"key": "en", "n_questions": 2, "n": 2, "mean": 0.75},
        ],
        # q2 has no register and is left out: standard = (1.0 + 0.0) / 2; colloquial has no value
        "by_register": [
            {"key": "colloquial", "n_questions": 1, "n": 0, "mean": None},
            {"key": "standard", "n_questions": 2, "n": 2, "mean": 0.5},
        ],
    }


def test_nfc_evidence_matches_nfc_stored_text(tmp_path: Path) -> None:
    import unicodedata
    from uuid import uuid4

    from evidencerag.core.evaluation.resolve import resolve
    from evidencerag.domain.ids import DocumentId

    raw = "এটি কীভাবে হয়"  # য় as U+09DF, a composition exclusion: NFC decomposes it
    stored = unicodedata.normalize("NFC", f"আজ {raw} বলুন")
    assert "য়" not in stored
    row = question("q1", raw, evidence=(("a.md", raw),))
    path = write_golden(tmp_path, [row])
    g = load_golden(path)
    q = g.questions[0]
    assert q.evidence[0].text == unicodedata.normalize("NFC", raw)
    span = resolve(q.evidence[0], stored, document_id=DocumentId(uuid4()), question_id=q.id)
    assert stored[span.start : span.end] == q.evidence[0].text
    assert g.sha256 == sha256_hex(path.read_bytes())  # identity over the raw bytes
