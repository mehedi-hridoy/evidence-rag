"""Sentence windows over a passage, for claim scoring (ADR-0052). Pure.

CORE LOGIC (claim/citation logic): written by the agent under the user's waiver.

An NLI model scores a claim low when the premise holds unrelated text around the evidence, so the
verifier also scores short windows of consecutive sentences and keeps the highest score. A Markdown
heading has the same effect inside a window, so windows end at headings and leave them out
(ADR-0055). Changing the split, the sizes, the ranking or the search order requires bumping
``WINDOW_VERSION``.
"""

import re
import unicodedata
from collections.abc import Sequence

from evidencerag.core.claims import split_sentences

WINDOW_VERSION = 2
SENTENCES_PER_WINDOW = 3
STRIDE = 2  # windows overlap by SENTENCES_PER_WINDOW - STRIDE sentences
MAX_UNIT_CHARS = 600  # a longer "sentence" (a table, a run-on line) is cut at whitespace

_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t][^\n]*)?$", re.MULTILINE)  # the whole line

# \w would cut Bangla words at their vowel signs, so split on whitespace and punctuation instead
_TOKEN_RE = re.compile(r"[^\s.,;:!?।॥()\[\]{}\"'“”‘’*#|_`>/-]+")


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
    """Slices of ``text`` of ``size`` consecutive sentences, every ``stride`` sentences.

    Together they cover every non-space character except Markdown heading lines, and none spans a
    heading. List items and table rows are lines, so each counts as a sentence. The whole passage
    and repeats are left out: the caller scores the whole passage, headings included, itself.
    """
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
    out.pop(text.strip(), None)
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
