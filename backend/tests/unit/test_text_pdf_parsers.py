import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)

from evidencerag.adapters.parsers import pdf, text
from evidencerag.domain.document import ParseRejected
from evidencerag.interfaces.parsers import PARSERS


def _pdf(pages: list[str | None]) -> bytes:
    """Hand-built text PDF: one Helvetica content stream per page (None = blank page)."""
    w = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = w._add_object(font)
    for content in pages:
        page = w.add_blank_page(width=200, height=200)
        if content is None:
            continue
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({content}) Tj ET".encode())
        page[NameObject("/Contents")] = w._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_txt_normalises_newlines_and_bom() -> None:
    doc = text.parse(b"\xef\xbb\xbfa\r\nb\rc")
    assert doc.text == "a\nb\nc"
    assert doc.parser_version == "txt-0.1.0"
    assert [(s.heading_path, s.start, s.end) for s in doc.sections] == [((), 0, 5)]


def test_txt_rejects_bad_utf8_empty_and_pdf() -> None:
    with pytest.raises(ValueError):
        text.parse(b"\xff\xfe")
    with pytest.raises(ValueError):
        text.parse(b"")
    with pytest.raises(ParseRejected):
        text.parse(b"%PDF-1.4 ...")


def test_pdf_pages_become_sections() -> None:
    doc = pdf.parse(_pdf(["Hello one", None, "Second page"]))
    assert doc.parser_version == "pdf-0.1.0"
    assert doc.text == "Hello one\n\nSecond page"
    assert [s.heading_path for s in doc.sections] == [("Page 1",), ("Page 3",)]
    assert doc.text[doc.sections[0].start : doc.sections[0].end] == "Hello one\n\n"
    assert doc.sections[-1].end == len(doc.text)


def test_pdf_without_text_is_rejected() -> None:
    with pytest.raises(ParseRejected, match="scanned PDFs are not supported"):
        pdf.parse(_pdf([None]))


def test_pdf_garbage_and_non_pdf_are_wrapped() -> None:
    with pytest.raises(ParseRejected):
        pdf.parse(b"%PDF-1.4 garbage")
    with pytest.raises(ParseRejected):
        pdf.parse(b"plain text")


def test_pdf_page_and_char_caps() -> None:
    data = _pdf(["a", "b", "c"])
    with pytest.raises(ParseRejected, match="pages"):
        pdf.parse(data, max_pages=2)
    with pytest.raises(ParseRejected, match="too large"):
        pdf.parse(data, max_chars=2)


def test_registry_covers_suffixes_and_sniffs_content() -> None:
    assert set(PARSERS) == {".md", ".txt", ".pdf"}
    with pytest.raises(ParseRejected):
        PARSERS[".md"](b"%PDF-1.4")
