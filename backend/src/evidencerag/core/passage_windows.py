"""Sentence windows over a passage, for claim scoring (ADR-0052). Pure.

CORE LOGIC (claim/citation logic): written by the agent under the user's waiver.

An NLI model scores a claim low when the premise holds unrelated text around the evidence, so the
verifier also scores short windows of consecutive sentences and keeps the highest score. A Markdown
heading has the same effect inside a window, so windows end at headings and leave them out
(ADR-0055). PDF pages break lines anywhere, so printed lines are joined first (ADR-0064). Changing
the split, the sizes, the ranking or the search order requires bumping ``WINDOW_VERSION``.
"""

import re
import unicodedata
from collections.abc import Sequence

from evidencerag.core.claims import split_sentences

WINDOW_VERSION = 3
SENTENCES_PER_WINDOW = 3
STRIDE = 2  # windows overlap by SENTENCES_PER_WINDOW - STRIDE sentences
MAX_UNIT_CHARS = 600  # a longer "sentence" (a table, a run-on line) is cut at whitespace

_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t][^\n]*)?$", re.MULTILINE)  # the whole line

# A line at least this long that does not end a sentence was broken by the page, not the writer.
_WRAPPED_FROM = 40
# list items, table rows, headings, quotes and code fences start a line on purpose; the bullets are
# those PDFs use, U+F0B7 being the one of Word
_NEW_ITEM_RE = re.compile(
    r"\s*(?:[-*+|#>`~=\u2010-\u2015\u2022\u2023\u2043\u25a0-\u25ff\u2700-\u27bf\uf000-\uf0ff]"
    r"|o\s|\(?(?:[^\W\d_]|[ivxIVX]{2,5}|\d{1,3}(?:\.\d{1,3})*)[.)]\s|\d{1,3}(?:\.\d{1,3})+\s|$)"
)
_CLOSED_RE = re.compile(r"[.!?।॥:|][\"')”’]*$")

# \w would cut Bangla words at their vowel signs, so split on whitespace and punctuation instead
_TOKEN_RE = re.compile(r"[^\s.,;:!?।॥()\[\]{}\"'“”‘’*#|_`>/-]+")


def join_wrapped_lines(text: str) -> str:
    """``text`` with the line breaks inside sentences removed: "engi-\\nneering is" becomes
    "engineering is". A line is joined to the next when it is long, does not end a sentence and the
    next is not a list item, table row or heading."""
    out: list[str] = []
    previous = ""  # the line above, as printed
    for line in text.split("\n"):
        wrapped = (
            len(previous.strip()) >= _WRAPPED_FROM
            and not _CLOSED_RE.search(previous.rstrip())
            and not _HEADING_RE.match(previous)
            and not _NEW_ITEM_RE.match(line)
        )
        previous = line
        if not wrapped:
            out.append(line)
            continue
        above, line = out[-1].rstrip(), line.strip()
        # "engi-" + "neering", but "Anglo-" + "Saxon" keeps its hyphen
        if above.endswith("-") and above[-2:-1].isalpha():
            out[-1] = (above[:-1] if line[:1].islower() else above) + line
        else:
            out[-1] = f"{above} {line}"
    return "\n".join(out)


def _pieces(text: str, start: int, end: int, limit: int) -> list[tuple[int, int]]:
    """``text[start:end]`` cut into spans of at most ``limit`` chars, at whitespace if possible."""
    out: list[tuple[int, int]] = []
    while end - start > limit:
        cut = start + limit
        while cut > start and not text[cut].isspace():
            cut -= 1
        if cut == start:  # no whitespace at all
            cut = start + limit
        out.append((start, cut))
        start = cut
        while start < end and text[start].isspace():
            start += 1
    if start < end:
        out.append((start, end))
    return out


def passage_windows(
    text: str,
    *,
    size: int = SENTENCES_PER_WINDOW,
    stride: int = STRIDE,
    max_unit_chars: int = MAX_UNIT_CHARS,
) -> list[str]:
    """Windows of ``size`` consecutive sentences, every ``stride`` sentences.

    Together they cover every non-space character except Markdown heading lines, and none spans a
    heading. List items and table rows are lines, so each counts as a sentence. The whole passage
    and repeats are left out: the caller scores the whole passage, headings included, itself.
    """
    whole = text.strip()
    text = join_wrapped_lines(text)
    if not 1 <= stride <= size or max_unit_chars < 1:
        raise ValueError("need 1 <= stride <= size and max_unit_chars >= 1")
    # By line, not by sentence: "## 2. Leave" is two sentences, and "# 5" can start one mid-line
    headings = [m.span() for m in _HEADING_RE.finditer(text)]
    sections: list[list[tuple[int, int]]] = [[]]
    for start, end in split_sentences(text):
        if any(a <= start < b for a, b in headings):
            sections.append([])
        else:
            sections[-1].extend(_pieces(text, start, end, max_unit_chars))
    out: dict[str, None] = {}
    for units in sections:
        for i in range(0, len(units), stride):
            last = min(i + size, len(units)) - 1
            out[text[units[i][0] : units[last][1]]] = None
            if last == len(units) - 1:
                break
    out.pop(whole, None)
    return list(out)


def _tokens(text: str) -> set[str]:
    """Lower-cased words, with every script's digits as ASCII: a number is often the only thing a
    Bangla claim shares with its English source."""
    ascii_digits = "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in text)
    return set(_TOKEN_RE.findall(ascii_digits.lower()))


def rank_windows(claim: str, windows: Sequence[str]) -> list[int]:
    """Indexes of ``windows``, most words shared with ``claim`` first; ties keep their order."""
    wanted = _tokens(claim)
    shared = [len(wanted & _tokens(w)) for w in windows]
    return sorted(range(len(windows)), key=lambda i: -shared[i])
