"""The document-parser registry shared by the API and the CLI.

Keyed by lowercase suffix (".md", ".txt", ".pdf"). Each parser also sniffs content: PDF
bytes (``%PDF-``) are rejected by the text parsers and non-PDF bytes by the PDF parser.
Read ``PARSERS`` at call time, not import time.
"""

from collections.abc import Mapping
from functools import partial

from evidencerag.adapters.parsers import pdf, text
from evidencerag.adapters.parsers.markdown import parse as parse_markdown
from evidencerag.domain.document import ParsedDocument, Parser, ParseRejected
from evidencerag.settings import Settings


def _markdown(data: bytes) -> ParsedDocument:
    if data.startswith(b"%PDF-"):
        raise ParseRejected("file content is a PDF, not text")
    return parse_markdown(data)


def build_parsers(settings: Settings) -> Mapping[str, Parser]:
    return {
        ".md": _markdown,
        ".txt": text.parse,
        ".pdf": partial(
            pdf.parse, max_pages=settings.max_pdf_pages, max_chars=settings.max_pdf_chars
        ),
    }


PARSERS: Mapping[str, Parser] = {
    ".md": _markdown,
    ".txt": text.parse,
    ".pdf": pdf.parse,
}
