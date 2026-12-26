"""Text-PDF parser (ING-2) built on PDFium, the engine of Chrome (ADR-0071).

``text`` is the non-empty pages' text joined with a blank line; each such page is one
section with heading path ``("Page N",)`` (N is the 1-based page number), or ``("Chapter 1:
Title", "Page N")`` when the PDF's bookmarks or printed contents give its chapters (ADR-0061).
Scanned (image-only) PDFs have no text layer and are rejected.

PDF engines reorder Bengali vowel signs and drop letters, so each page with Bengali characters has
its text re-extracted with Poppler's ``pdftotext -raw``, run as a separate program (ADR-0054). If
that fails the file is rejected: garbled text is never returned.
"""

import ctypes
import os
import re
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from bisect import bisect_right
from collections.abc import Iterator
from itertools import islice

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from evidencerag.adapters.parsers.common import check_fonts, check_text, is_legacy_font, nfc
from evidencerag.core.books import contents_titles, outline_titles
from evidencerag.domain.document import (
    ParsedDocument,
    ParseRejected,
    Section,
    TooManyPages,
)

PARSER_VERSION: str = "pdf-0.4.0"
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


class ExtractorFailed(ParseRejected):
    """``pdftotext`` could not be used. ``reason`` is for the server log and never holds document
    content. The parse worker's own output is discarded, so the parent process logs it."""

    def __init__(self, message: str, reason: str = "") -> None:
        super().__init__(message)  # ``args`` rebuilds the exception; ``reason`` follows as state
        self.reason = reason


def _die_with_parent() -> None:
    """The ingest service kills a late or abandoned parse worker; its child must go too."""
    if _LIBC is not None:
        _LIBC.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)


def _pdftotext(data: bytes, max_bytes: int) -> bytes:
    """``pdftotext -raw`` output, read up to ``max_bytes + 1``. The child inherits the parse
    worker's memory ceiling."""
    deadline = time.monotonic() + _POPPLER_TIMEOUT_S
    timed_out = f"timed out after {_POPPLER_TIMEOUT_S:g} s"
    # Nothing of the server's environment (API key, database password) reaches the child.
    env = {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C.UTF-8"}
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
                env=env,
            ) as process:
                try:
                    assert process.stdout is not None
                    with selectors.DefaultSelector() as selector:
                        selector.register(process.stdout, selectors.EVENT_READ)
                        while len(output) <= max_bytes:
                            left = deadline - time.monotonic()
                            if left <= 0 or not selector.select(left):
                                raise ExtractorFailed(_NO_BANGLA, timed_out)
                            chunk = os.read(process.stdout.fileno(), 65536)
                            if not chunk:
                                break
                            output += chunk
                    complete = len(output) <= max_bytes
                    if complete and process.wait(max(0.0, deadline - time.monotonic())) != 0:
                        raise ExtractorFailed(_NO_BANGLA, f"exit code {process.returncode}")
                finally:
                    process.kill()  # no-op once it has exited
    except subprocess.TimeoutExpired as exc:
        raise ExtractorFailed(_NO_BANGLA, timed_out) from exc
    except (OSError, subprocess.SubprocessError) as exc:  # not installed, not executable, ...
        raise ExtractorFailed(_NO_BANGLA, f"could not run: {type(exc).__name__}") from exc
    return bytes(output)


def _too_long_message(max_chars: int) -> str:
    return f"PDF has more than {max_chars:,} characters of text; split it and upload the parts"


def _with_bangla_pages(
    data: bytes, pages: list[tuple[int, str]], count: int, max_chars: int
) -> list[tuple[int, str]]:
    """``pages`` of a ``count``-page PDF, with the text of each Bengali page taken from Poppler."""
    max_bytes = 4 * max_chars + 64 * 1024  # UTF-8 plus page breaks and dropped whitespace
    output = _pdftotext(data, max_bytes)
    if len(output) > max_bytes:
        raise ExtractorFailed(_too_long_message(max_chars), f"more than {max_bytes} output bytes")
    raw = output.decode("utf-8", errors="replace").split("\f")
    if len(raw) != count + 1:  # every page ends in a form feed; anything else shifts numbers
        raise ExtractorFailed(_NO_BANGLA, f"{len(raw) - 1} pages in the output, expected {count}")
    merged: list[tuple[int, str]] = []
    for number, text in pages:
        if _BENGALI.search(text):
            text = _normalise(raw[number - 1])
            if not _BENGALI.search(text):
                raise ExtractorFailed(_NO_BANGLA, f"no Bangla in the output for page {number}")
        merged.append((number, text))
    if sum(len(text) for _, text in merged) > max_chars:
        raise ParseRejected(_too_long_message(max_chars))
    return merged


MAX_BOOKMARKS = 5000
_BLANK = re.compile(r"[\s\x00-\x1f\x7f\ufeff]+")


def _bookmarks(pdf: pdfium.PdfDocument) -> list[tuple[int, str, int]]:
    """``(level, title, page number)`` of the PDF's bookmarks. Many PDFs have none, or broken ones:
    they only name chapters, so a broken one is left out and never rejects the file."""
    found: list[tuple[int, str, int]] = []
    try:
        for mark in islice(pdf.get_toc(), MAX_BOOKMARKS):
            try:
                dest = mark.get_dest()
                page = None if dest is None else dest.get_index()
                name = _BLANK.sub(" ", nfc(mark.get_title())).strip()[:200]
            except Exception:
                continue
            if page is not None and name:
                found.append((mark.level + 1, name, page + 1))
    except Exception:
        return found
    return found


def _font_name(font: object) -> str:
    size = raw.FPDFFont_GetBaseFontName(font, None, 0)
    if size <= 1:
        return ""
    name = ctypes.create_string_buffer(size)
    raw.FPDFFont_GetBaseFontName(font, name, size)
    return name.value.decode("utf-8", "replace")


def _glyphs(text: pdfium.PdfTextPage) -> Iterator[tuple[str, str]]:
    """``(font name, character)``. The name is looked up once per run of characters."""
    names: dict[int, str] = {}
    for i in range(text.count_chars()):
        obj = raw.FPDFText_GetTextObject(text, i)
        if not obj:  # a space or line break that PDFium added
            continue
        key = ctypes.cast(obj, ctypes.c_void_p).value or 0
        if key not in names:
            names[key] = _font_name(raw.FPDFTextObj_GetFont(obj))
        yield names[key], chr(raw.FPDFText_GetUnicode(text, i))


def _page_text(page: pdfium.PdfPage) -> str:
    text = page.get_textpage()
    try:
        fonts = {
            _font_name(raw.FPDFTextObj_GetFont(o))
            for o in page.get_objects([raw.FPDF_PAGEOBJ_TEXT])
        }
        if any(is_legacy_font(name) for name in fonts):
            check_fonts(_glyphs(text))
        # PDFium marks a hyphen at the end of a line with one of these.
        return _normalise(text.get_text_range().replace("\x02", "-").replace("\ufffe", "-"))
    finally:
        text.close()


def parse(
    data: bytes, *, max_pages: int = 1200, max_chars: int = 4 * 1024 * 1024
) -> ParsedDocument:
    """Extract page text. Every failure is a ``ParseRejected`` with a safe message."""
    if not data.startswith(b"%PDF-"):
        raise ParseRejected("file content is not a PDF")
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower() or "security" in str(exc).lower():
            raise ParseRejected("encrypted PDFs are not supported") from exc
        raise ParseRejected("PDF could not be read") from exc
    pages: list[tuple[int, str]] = []
    try:
        count = len(pdf)
        if count > max_pages:
            raise TooManyPages(
                f"PDF has {count} pages and the limit is {max_pages} pages; "
                "split it and upload the parts"
            )
        bookmarks = _bookmarks(pdf)
        total = 0
        for number in range(1, count + 1):
            page = pdf[number - 1]
            page_text = _page_text(page)
            page.close()
            if page_text:
                total += len(page_text)
                if total > max_chars:
                    raise ParseRejected(_too_long_message(max_chars))
                pages.append((number, page_text))
    except ParseRejected:  # includes LegacyBangla
        raise
    except Exception as exc:
        raise ParseRejected("PDF could not be read") from exc
    finally:
        pdf.close()
    if not pages:
        raise ParseRejected(
            "no text found, only images or blank pages: scanned PDFs are not supported "
            "(there is no OCR)"
        )
    if any(_BENGALI.search(t) for _, t in pages):
        pages = _with_bangla_pages(data, pages, count, max_chars)

    check_text("\n".join(t for _, t in pages))  # whole document, not per page
    titles = outline_titles(bookmarks) or contents_titles(pages)
    starts = sorted(titles)
    parts: list[str] = []
    sections: list[Section] = []
    pos = 0
    for i, (number, page_text) in enumerate(pages):
        start = pos
        chunk = page_text + (_SEP if i < len(pages) - 1 else "")
        parts.append(chunk)
        pos += len(chunk)
        at = bisect_right(starts, number)
        chapter = (titles[starts[at - 1]],) if at else ()
        sections.append(Section(heading_path=(*chapter, f"Page {number}"), start=start, end=pos))
    return ParsedDocument(
        text="".join(parts), sections=tuple(sections), parser_version=PARSER_VERSION
    )
