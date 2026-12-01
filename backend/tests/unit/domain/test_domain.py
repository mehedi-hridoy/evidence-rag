import ast
import dataclasses
import pathlib
import sys
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from uuid import UUID

import pytest

import evidencerag.domain as domain_pkg
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.collection import Collection
from evidencerag.domain.document import Document, ParsedDocument, Section
from evidencerag.domain.evidence import EvidenceQuote, EvidenceSpan
from evidencerag.domain.ids import CollectionId, DocumentId, QuestionId
from evidencerag.domain.question import Question, QuestionType

DOC_ID = DocumentId(UUID("00000000-0000-7000-8000-000000000001"))
COL_ID = CollectionId(UUID("00000000-0000-7000-8000-000000000002"))
NOW = datetime(2026, 1, 1, tzinfo=UTC)
HASH = "a" * 64
TEXT = "# A\nhello\n## B\nworld\n"  # len 21


def sec(start: int, end: int, path: tuple[str, ...] = ()) -> Section:
    return Section(heading_path=path, start=start, end=end)


def make_doc(**over: Any) -> Document:
    kw: dict[str, Any] = {
        "id": DOC_ID,
        "collection_id": COL_ID,
        "filename": "a.md",
        "content_hash": HASH,
        "parser_version": "md-1",
        "text": TEXT,
        "sections": (sec(0, 10, ("A",)), sec(10, 21, ("A", "B"))),
        "created_at": NOW,
    }
    kw.update(over)
    return Document(**kw)


def make_chunk(**over: Any) -> Chunk:
    kw: dict[str, Any] = {
        "document_id": DOC_ID,
        "ord": 0,
        "start": 0,
        "end": 5,
        "token_count": 2,
        "heading_path": ("A",),
        "text": "# A\nh",
    }
    kw.update(over)
    return Chunk(**kw)


def make_question(**over: Any) -> Question:
    kw: dict[str, Any] = {
        "id": QuestionId("fa-017"),
        "text": "q?",
        "type": QuestionType.DIRECT,
        "paraphrased": False,
        "answerable": True,
        "reference_answer": "a",
        "evidence": (EvidenceQuote(doc="a.md", text=" verbatim "),),
    }
    kw.update(over)
    return Question(**kw)


# 1. construction, frozen, equality, hash
def test_valid_construction_frozen_eq_hash() -> None:
    d = make_doc()
    assert d == make_doc()
    assert hash(d) == hash(make_doc())
    with pytest.raises(dataclasses.FrozenInstanceError):
        d.filename = "x"  # type: ignore[misc]
    assert Collection(id=COL_ID, name="n", created_at=NOW).name == "n"
    assert make_chunk() == make_chunk()
    assert make_question().evidence[0].text == " verbatim "


# 2. ranges
@pytest.mark.parametrize("start,end", [(3, 3), (5, 3), (-1, 3)])
def test_bad_ranges_raise(start: int, end: int) -> None:
    with pytest.raises(ValueError, match="start"):
        sec(start, end)
    with pytest.raises(ValueError, match="start"):
        EvidenceSpan(document_id=DOC_ID, start=start, end=end)
    with pytest.raises(ValueError, match="start"):
        make_chunk(start=start, end=end, text="x" * max(end - start, 0))


def test_minimal_ranges_pass() -> None:
    sec(0, 1)
    EvidenceSpan(document_id=DOC_ID, start=0, end=1)
    make_chunk(start=0, end=1, text="x")


# 3. chunk
def test_chunk_invariants() -> None:
    with pytest.raises(ValueError, match="text"):
        make_chunk(text="shor")
    with pytest.raises(ValueError, match="token_count"):
        make_chunk(token_count=0)
    with pytest.raises(ValueError, match="ord"):
        make_chunk(ord=-1)


# 4. heading path
def test_heading_path() -> None:
    sec(0, 1, ())
    make_chunk(heading_path=())
    with pytest.raises(ValueError, match="heading_path"):
        sec(0, 1, ("A", "  "))
    with pytest.raises(ValueError, match="heading_path"):
        make_chunk(heading_path=("",))


# 5. tiling
@pytest.mark.parametrize(
    "sections",
    [
        (sec(0, 9), sec(10, 21)),  # gap
        (sec(0, 11), sec(10, 21)),  # overlap
        (sec(1, 10), sec(10, 21)),  # bad first start
        (sec(0, 10), sec(10, 20)),  # bad last end
        (),  # empty
    ],
)
def test_tiling_violations_raise(sections: tuple[Section, ...]) -> None:
    with pytest.raises(ValueError, match="sections"):
        make_doc(sections=sections)
    with pytest.raises(ValueError, match="sections"):
        ParsedDocument(text=TEXT, sections=sections, parser_version="md-1")


def test_parsed_document() -> None:
    p = ParsedDocument(text="abc", sections=(sec(0, 3),), parser_version="v")
    assert p.sections[0].end == 3
    with pytest.raises(ValueError, match="text"):
        ParsedDocument(text="", sections=(sec(0, 1),), parser_version="v")
    with pytest.raises(ValueError, match="parser_version"):
        ParsedDocument(text="abc", sections=(sec(0, 3),), parser_version="")


# 6. document / collection
@pytest.mark.parametrize("h", ["a" * 63, "A" * 64, "g" * 64, "a" * 65, ""])
def test_bad_hash(h: str) -> None:
    with pytest.raises(ValueError, match="content_hash"):
        make_doc(content_hash=h)


def test_document_misc() -> None:
    make_doc(filename="a/b.md")
    with pytest.raises(ValueError, match="filename"):
        make_doc(filename="")
    with pytest.raises(ValueError, match="parser_version"):
        make_doc(parser_version="")
    with pytest.raises(ValueError, match="created_at"):
        make_doc(created_at=datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="text"):
        make_doc(text="", sections=())


def test_collection_invariants() -> None:
    with pytest.raises(ValueError, match="name"):
        Collection(id=COL_ID, name="  ", created_at=NOW)
    with pytest.raises(ValueError, match="created_at"):
        Collection(id=COL_ID, name="n", created_at=datetime(2026, 1, 1))


# 7. question
def test_question_invariants() -> None:
    q2 = (EvidenceQuote(doc="a", text="x"), EvidenceQuote(doc="b", text="y"))
    with pytest.raises(ValueError, match="answerable"):
        make_question(answerable=False)
    with pytest.raises(ValueError, match="answerable"):
        make_question(type=QuestionType.UNANSWERABLE, answerable=True, evidence=())
    with pytest.raises(ValueError, match="evidence"):
        make_question(evidence=())
    with pytest.raises(ValueError, match="reference_answer"):
        make_question(reference_answer=" ")
    with pytest.raises(ValueError, match="evidence"):
        make_question(type=QuestionType.UNANSWERABLE, answerable=False)  # has evidence
    with pytest.raises(ValueError, match="evidence"):
        make_question(type=QuestionType.MULTI_PASSAGE)  # only 1 quote
    make_question(type=QuestionType.MULTI_PASSAGE, evidence=q2)


def test_paraphrased_unanswerable_passes() -> None:
    q = make_question(
        type=QuestionType.UNANSWERABLE,
        answerable=False,
        paraphrased=True,
        reference_answer="",
        evidence=(),
    )
    assert q.paraphrased and not q.answerable


def test_evidence_quote_invariants() -> None:
    with pytest.raises(ValueError, match="text"):
        EvidenceQuote(doc="a", text="")
    with pytest.raises(ValueError, match="doc"):
        EvidenceQuote(doc="", text="x")


# 8. enum
def test_question_type() -> None:
    for t in QuestionType:
        assert QuestionType(t.value) is t
    assert {t.value for t in QuestionType} == {
        "direct",
        "multi_passage",
        "condition",
        "unanswerable",
    }
    with pytest.raises(ValueError):
        QuestionType("bogus")


# 9. layering
def test_domain_imports_only_stdlib_and_itself() -> None:
    pkg_dir = pathlib.Path(domain_pkg.__file__).parent
    for path in pkg_dir.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            for m in mods:
                top = m.split(".")[0]
                if top == "evidencerag":
                    assert m.startswith("evidencerag.domain"), (path.name, m)
                else:
                    assert top in sys.stdlib_module_names, (path.name, m)


class _NoOffset(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None


def test_tzinfo_without_offset_is_rejected() -> None:
    bad = datetime(2026, 1, 1, tzinfo=_NoOffset())
    with pytest.raises(ValueError, match="created_at"):
        Collection(id=COL_ID, name="n", created_at=bad)
    with pytest.raises(ValueError, match="created_at"):
        make_doc(created_at=bad)


def test_question_id_and_text_must_not_be_blank() -> None:
    with pytest.raises(ValueError, match="id"):
        make_question(id=QuestionId("  "))
    with pytest.raises(ValueError, match="text"):
        make_question(text=" \n")
