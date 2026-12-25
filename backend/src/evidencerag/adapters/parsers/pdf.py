"""Text-PDF parser (ING-2) built on pdfplumber (ADR-0019).

``text`` is the non-empty pages' text joined with a blank line; each such page is one
section with heading path ``("Page N",)`` (N is the 1-based page number). Scanned
(image-only) PDFs have no text layer and are rejected.

pdfminer reorders Bengali vowel signs and drops letters, so a PDF with Bengali characters has its
text re-extracted with Poppler's ``pdftotext -raw``, run as a separate program (ADR-0054). If that
fails the file is rejected: garbled text is never returned.
"""

import ctypes
import io
import os
import re
import selectors
import signal
import subprocess
import sys
import tempfile
import time

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect

from evidencerag.adapters.parsers.common import check_fonts, check_text, nfc
from evidencerag.domain.document import ParsedDocument, ParseRejected, Section

PARSER_VERSION: str = "pdf-0.2.0"
_SEP = "\n\n"
_BENGALI = re.compile("[\u0980-\u09ff]")

_PDFTOTEXT = "pdftotext"
_POPPLER_TIMEOUT_S = 60.0
_NO_BANGLA = (
    "this PDF has Bangla text that the server could not read correctly "
    "(its Bangla text extractor is missing or failed), so it was not stored"
)
_PR_SET_PDEATHSIG = 1
# Loaded here because the child, between fork and exec, must not import anything.
_LIBC = ctypes.CDLL(None) if sys.platform == "linux" else None


def _normalise(text: str) -> str:
    text = nfc(text).replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _die_with_parent() -> None:
    """The ingest service kills a late or abandoned parse worker; its child must go too."""
    if _LIBC is not None:
        _LIBC.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)


def _pdftotext(data: bytes, max_bytes: int) -> bytes:
    """``pdftotext -raw`` output, read up to ``max_bytes + 1``. The child inherits the parse
    worker's memory ceiling."""
    deadline = time.monotonic() + _POPPLER_TIMEOUT_S
    output = bytearray()
    try:
        # An unnamed, owner-only file as stdin: nothing to clean up and no pipe deadlock.
        with tempfile.TemporaryFile() as source:
            source.write(data)
            source.seek(0)
            with subprocess.Popen(
                [_PDFTOTEXT, "-raw", "-enc", "UTF-8", "-", "-"],
                stdin=source,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                preexec_fn=_die_with_parent,
            ) as process:
                try:
                    assert process.stdout is not None
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout, selectors.EVENT_READ)
                        while len(output) <= max_bytes:
                            left = deadline - time.monotonic()
                            if left <= 0 or not selector.select(left):
                                raise ParseRejected(_NO_BANGLA)
                            chunk = os.read(process.stdout.fileno(), 65536)
                            if not chunk:
                                break
                            output += chunk
                    complete = len(output) <= max_bytes
                    if complete and process.wait(max(0.0, deadline - time.monotonic())) != 0:
                        raise ParseRejected(_NO_BANGLA)
                finally:
                    process.kill()  # no-op once it has exited
    except (OSError, subprocess.SubprocessError) as exc:
        raise ParseRejected(_NO_BANGLA) from exc
    return bytes(output)


def _too_long(max_chars: int) -> ParseRejected:
    return ParseRejected(
        f"PDF has more than {max_chars:,} characters of text; split it and upload the parts"
    )


def _bangla_pages(data: bytes, count: int, max_chars: int) -> list[tuple[int, str]]:
    """The non-empty pages of a ``count``-page PDF as ``(page number, text)``, via Poppler."""
    max_bytes = 4 * max_chars + 64 * 1024  # UTF-8 plus page breaks and dropped whitespace
    output = _pdftotext(data, max_bytes)
    if len(output) > max_bytes:
        raise _too_long(max_chars)
    raw = output.decode("utf-8", errors="replace").split("\f")
    if len(raw) != count + 1:  # every page ends in a form feed; anything else shifts numbers
        raise ParseRejected(_NO_BANGLA)
    pages = [(n, text) for n, page in enumerate(raw[:count], start=1) if (text := _normalise(page))]
    if sum(len(text) for _, text in pages) > max_chars:
        raise _too_long(max_chars)
    if not any(_BENGALI.search(text) for _, text in pages):
        raise ParseRejected(_NO_BANGLA)
    return pages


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
                        raise _too_long(max_chars)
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
    if any(_BENGALI.search(t) for _, t in pages):
        pages = _bangla_pages(data, count, max_chars)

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
