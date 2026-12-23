"""Text-PDF parser (ING-2) built on pdfplumber (ADR-0019).

``text`` is the non-empty pages' text joined with a blank line; each such page is one
section with heading path ``("Page N",)`` (N is the 1-based page number). Scanned
(image-only) PDFs have no text layer and are rejected.
"""

import io
import re

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect

from evidencerag.adapters.parsers.common import check_fonts, check_text, nfc
from evidencerag.domain.document import ParsedDocument, ParseRejected, Section

PARSER_VERSION: str = "pdf-0.1.1"
_SEP = "\n\n"


def _normalise(text: str) -> str:
    text = nfc(text).replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse(data: bytes, *, max_pages: int = 500, max_chars: int = 4 * 1024 * 1024) -> ParsedDocument:
    """Extract page text. Every failure is a ``ParseRejected`` with a safe message."""
    if not data.startswith(b"%PDF-"):
        raise ParseRejected("file content is not a PDF")
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            count = len(pdf.pages)
            if count > max_pages:
                raise ParseRejected(
                    f"PDF has {count} pages and the limit is {max_pages} pages; "
                    "split it and upload the parts"
                )
            pages: list[tuple[int, str]] = []
            total = 0
            for number, page in enumerate(pdf.pages, start=1):
                check_fonts((str(c.get("fontname", "")), c["text"]) for c in page.chars)
                page_text = _normalise(page.extract_text() or "")
                page.close()  # free pdfminer layout objects page by page
                if page_text:
                    total += len(page_text)
                    if total > max_chars:
                        raise ParseRejected(
                            f"PDF has more than {max_chars:,} characters of text; "
                            "split it and upload the parts"
                        )
                    pages.append((number, page_text))
    except ParseRejected:  # includes LegacyBangla
        raise
    except (PDFEncryptionError, PDFPasswordIncorrect) as exc:
        raise ParseRejected("encrypted PDFs are not supported") from exc
    except Exception as exc:  # pdfminer raises many types on malformed input
        if "password" in str(exc).lower() or "encrypt" in str(exc).lower():
            raise ParseRejected("encrypted PDFs are not supported") from exc
        raise ParseRejected("PDF could not be read") from exc
    if not pages:
        raise ParseRejected(
            "no text found, only images or blank pages: scanned PDFs are not supported "
            "(there is no OCR)"
        )

    check_text("\n".join(t for _, t in pages))  # whole document, not per page
    parts: list[str] = []
    sections: list[Section] = []
    pos = 0
    for i, (number, page_text) in enumerate(pages):
        start = pos
        chunk = page_text + (_SEP if i < len(pages) - 1 else "")
        parts.append(chunk)
        pos += len(chunk)
        sections.append(Section(heading_path=(f"Page {number}",), start=start, end=pos))
    return ParsedDocument(
        text="".join(parts), sections=tuple(sections), parser_version=PARSER_VERSION
    )
