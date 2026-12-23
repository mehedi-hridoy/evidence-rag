"""Plain-text parser (ING-2): normalised text, one section with an empty heading path."""

from evidencerag.adapters.parsers.common import check_text, nfc
from evidencerag.domain.document import ParsedDocument, ParseRejected, Section

PARSER_VERSION: str = "txt-0.1.1"


def parse(data: bytes) -> ParsedDocument:
    """Decode strict UTF-8, strip a BOM, NFC, normalise newlines to LF.

    Raises:
        ValueError: invalid UTF-8, empty input, or the bytes are really a PDF.
        LegacyBangla: the text looks Bijoy/SutonnyMJ-encoded (a ``ParseRejected``).
    """
    if data.startswith(b"%PDF-"):
        raise ParseRejected("file content is a PDF, not text")
    text = nfc(data.decode("utf-8").removeprefix("﻿"))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        raise ValueError("document is empty")
    check_text(text)
    return ParsedDocument(
        text=text,
        sections=(Section(heading_path=(), start=0, end=len(text)),),
        parser_version=PARSER_VERSION,
    )
