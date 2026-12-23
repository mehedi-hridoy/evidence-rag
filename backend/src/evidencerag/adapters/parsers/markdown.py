"""Markdown parser: normalise bytes to text and split it into heading sections.

Issue #12. Decisions 3 and 6 (previously open): an empty ATX heading (``#`` alone) is not
treated as a heading (it stays inside the previous section); a multi-line setext heading
joins its lines with a single space and its section starts at the paragraph's first line.

Contract
--------
``parse(data)`` returns a ``ParsedDocument`` where:

* ``text`` is the normalised document text. Every offset in ``sections`` (and, later,
  in chunks, spans and citations) indexes into THIS string, never the raw bytes.
* ``sections`` tile ``text``: the first starts at 0, each ``end`` equals the next
  ``start``, the last ends at ``len(text)``, none is empty.
* A section's range INCLUDES its heading (for setext, the whole heading paragraph and
  the underline). ``text[s.start:s.end]`` therefore starts with the heading.
  CommonMark: a setext underline turns the WHOLE preceding paragraph into the heading,
  so ``body\nSub\n---`` is one H2 whose text spans two lines.
* Content before the first heading (including front matter) forms a leading section
  with ``heading_path == ()``. It is omitted when the first heading is at offset 0.
* No headings at all gives exactly ``Section(heading_path=(), start=0, end=len(text))``.
* ``parser_version`` is ``PARSER_VERSION``. Bump it whenever output can change for any
  input; the snapshot test enforces this.
* Empty input (after normalisation) raises ``ValueError``, because
  ``ParsedDocument`` requires non-empty text. Invalid UTF-8 also raises
  ``ValueError`` (``UnicodeDecodeError`` is a subclass).

Decisions the implementer must make (the tests assume the DEFAULT shown; change the
tests together with the code if you decide otherwise, and bump PARSER_VERSION)

1. Normalisation. DEFAULT: decode UTF-8, strip a leading BOM, convert CRLF and lone CR
   to LF. Trailing whitespace is NOT stripped (keeps offsets simple and lossless
   apart from line endings). NFC is applied (md-0.1.1), before any offset is computed.
2. What ``text`` is. DEFAULT: the raw Markdown source after normalisation, markup kept
   (``**``, links, code fences, front matter all stay). Stripping markup would make
   offsets depend on a renderer and break span resolution against the source.
3. Heading text in ``heading_path``. DEFAULT: the heading line content with the ATX
   marker, optional closing ``#`` sequence and surrounding whitespace removed; inline
   markup is kept verbatim. Decide what to do with a heading whose text is empty
   (``#`` alone): path elements must not be blank, so skip it as a heading, or use a
   placeholder. Untested.
4. Nesting. DEFAULT: a stack of (level, text). A new heading of level L pops every entry
   with level >= L, then pushes itself; its path is the texts on the stack. A level
   jump (H1 then H3) does NOT invent a placeholder for H2: the path is (h1, h3).
   Starting with H2 or H3 is fine: the stack is simply empty below it.
5. Front matter. DEFAULT: a YAML block opened by ``---`` on line 1 and closed by the next
   ``---`` or ``...`` line is plain preamble text (path ``()``), never a heading.
6. Multi-line setext headings. OPEN (no test): the heading text is the whole paragraph
   above the underline. Decide whether the path element joins its lines (with a space or
   a newline; elements must be non-blank) and that the section starts at the
   paragraph's FIRST line, not the line just above the underline. Tests only use
   single-line setext headings, preceded by a blank line.
Known gap: ``#`` lines inside HTML comments or ``<div>`` blocks still count as headings.
   A trailing MkDocs attribute block (``{ #slug }``) is stripped from heading text only;
   section offsets still cover the original line.
7. Fences. A fence opens with up to 3 spaces of indent and 3+ backticks or tildes (a
   backtick fence's info string must not contain a backtick). It closes on a line with
   the same character, at least as many characters, up to 3 spaces of indent, and only
   whitespace after the fence characters. Indented (4+ spaces) lines are code, not
   headings, and ``#tag`` (no space after ``#``) is not a heading.
"""

import re

from evidencerag.adapters.parsers.common import check_text, nfc
from evidencerag.domain.document import ParsedDocument, Section

PARSER_VERSION: str = "md-0.1.1"

_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*))?$")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_BLOCK_OPEN = re.compile(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)|^ {0,3}>")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_BREAK = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")


def _split_lines(text: str) -> list[str]:
    """Split on "\\n" only (str.splitlines also splits on \\x0b, \\x0c, \\x85, U+2028...)."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def _strip_attr(title: str) -> str:
    """Drop a trailing MkDocs attr_list block ``{ #slug }`` (linear; no regex backtracking)."""
    t = title.rstrip()
    if not t.endswith("}"):
        return title
    body = t[:-1]
    lo = body.rfind("}") + 1
    i = body.find("{", lo)
    while i != -1:
        j = i + 1
        while j < len(body) and body[j].isspace():
            j += 1
        if j < len(body) and body[j] == "#":
            return title[:i]
        i = body.find("{", i + 1)
    return title


def _strip_atx_close(text: str) -> str:
    """Drop an optional closing ``#`` sequence (must follow whitespace or be the whole text)."""
    t = text.rstrip(" \t")
    head = t.rstrip("#")
    if len(head) == len(t):
        return text
    if not head:
        return ""
    if head[-1] in " \t":
        return head.rstrip(" \t")
    return text


def _clean(title: str) -> str:
    return _strip_attr(title).strip()


def _normalise(data: bytes) -> str:
    text = data.decode("utf-8")  # strict; UnicodeDecodeError is a ValueError
    text = nfc(text.removeprefix("\ufeff"))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        raise ValueError("document is empty")
    check_text(text)
    return text


def _front_matter_end(lines: list[str]) -> int:
    """Index one past the closing line of a front-matter block, or 0 if there is none."""
    if not lines or lines[0].rstrip() != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            return i + 1
    return 0


def _scan_headings(lines: list[str], offsets: list[int]) -> list[tuple[int, int, str]]:
    """Return (start_offset, level, text) for every heading, in document order."""
    headings: list[tuple[int, int, str]] = []
    i = _front_matter_end(lines)
    para: int | None = None  # index of the first line of the current paragraph
    fence: tuple[str, int] | None = None
    while i < len(lines):
        line = lines[i].rstrip("\n")
        if fence is not None:
            stripped = line.strip(" ")
            ind = len(line) - len(line.lstrip(" "))
            ch, n = fence
            closer = stripped.rstrip()
            if ind <= 3 and len(closer) >= n and set(closer) == {ch}:
                fence = None
            i += 1
            continue
        if not line.strip():
            para = None
        elif (m := _FENCE_OPEN.match(line)) and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = (m.group(1)[0], len(m.group(1)))
            para = None
        elif (m := _ATX.match(line)) is not None:
            text = _clean(_strip_atx_close((m.group(2) or "").strip()))
            if text:
                headings.append((offsets[i], len(m.group(1)), text))
            para = None
        elif para is not None and (m := _SETEXT.match(line)) is not None:
            level = 1 if m.group(1)[0] == "=" else 2
            text = _clean(" ".join(part.strip() for part in lines[para:i]))
            if text:
                headings.append((offsets[para], level, text))
            para = None
        elif _BREAK.match(line):
            para = None
        elif para is None and (line.startswith(("    ", "\t")) or _BLOCK_OPEN.match(line)):
            pass  # indented code, list item or blockquote: never starts a setext paragraph
        elif para is None:
            para = i
        i += 1
    return headings


def parse(data: bytes) -> ParsedDocument:
    """Parse Markdown bytes into normalised text plus tiling heading sections.

    Raises:
        ValueError: ``data`` is empty after normalisation, or is not valid UTF-8.
    """
    text = _normalise(data)
    lines = _split_lines(text)
    offsets: list[int] = []
    pos = 0
    for line in lines:
        offsets.append(pos)
        pos += len(line)

    headings = _scan_headings(lines, offsets)
    if not headings:
        return ParsedDocument(
            text=text,
            sections=(Section(heading_path=(), start=0, end=len(text)),),
            parser_version=PARSER_VERSION,
        )

    sections: list[Section] = []
    if headings[0][0] > 0:
        sections.append(Section(heading_path=(), start=0, end=headings[0][0]))
    stack: list[tuple[int, str]] = []
    for idx, (start, level, title) in enumerate(headings):
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        end = headings[idx + 1][0] if idx + 1 < len(headings) else len(text)
        sections.append(Section(heading_path=tuple(t for _, t in stack), start=start, end=end))
    return ParsedDocument(text=text, sections=tuple(sections), parser_version=PARSER_VERSION)
