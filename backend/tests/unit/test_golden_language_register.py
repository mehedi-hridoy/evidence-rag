"""#146: optional language/register fields, v1 files unchanged, language/register split."""

from pathlib import Path
from typing import Any

import pytest
from run_fixtures import question, write_golden

from evidencerag.adapters.golden import GoldenFormatError, load_golden
from evidencerag.domain.canonical import sha256_hex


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
