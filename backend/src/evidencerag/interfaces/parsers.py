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


def _capped(parser: Parser, max_chars: int, data: bytes) -> ParsedDocument:
    """Text files get the same text ceiling as PDFs; the file limit alone would allow 50 MB.

    A module function, used through ``partial``, so that it can be sent to the parse worker.
    """
    if len(data) > max_chars and len(data.decode("utf-8", "replace")) > max_chars:
        raise ParseRejected(
            f"the file has more than {max_chars:,} characters of text; split it into smaller files"
        )
    return parser(data)


def build_parsers(settings: Settings) -> Mapping[str, Parser]:
    return {
        ".md": partial(_capped, _markdown, settings.max_pdf_chars),
        ".txt": partial(_capped, text.parse, settings.max_pdf_chars),
        ".pdf": partial(
            pdf.parse, max_pages=settings.max_pdf_pages, max_chars=settings.max_pdf_chars
        ),
    }


# The default limits, for the CLI.
_MAX_CHARS: int = Settings.model_fields["max_pdf_chars"].default

PARSERS: Mapping[str, Parser] = {
    ".md": partial(_capped, _markdown, _MAX_CHARS),
    ".txt": partial(_capped, text.parse, _MAX_CHARS),
    ".pdf": pdf.parse,
}
