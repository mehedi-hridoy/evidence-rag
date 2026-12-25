"""Sentence windows over a passage, for claim scoring (ADR-0052). Pure.

CORE LOGIC (claim/citation logic): written by the agent under the user's waiver.

An NLI model scores a claim low when the premise holds unrelated text around the evidence, so the
verifier also scores short windows of consecutive sentences and keeps the highest score. Changing
the split, the sizes, the ranking or the search order requires bumping ``WINDOW_VERSION``.
"""

import re
from collections.abc import Sequence

from evidencerag.core.claims import split_sentences

WINDOW_VERSION = 1
SENTENCES_PER_WINDOW = 3
STRIDE = 2  # windows overlap by SENTENCES_PER_WINDOW - STRIDE sentences
MAX_UNIT_CHARS = 600  # a longer "sentence" (a table, a run-on line) is cut at whitespace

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

    Together they cover every non-space character. Headings, list items and table rows are lines,
    so each counts as a sentence. The whole passage and repeats are left out: the caller scores
    the whole passage itself.
    """
    if not 1 <= stride <= size or max_unit_chars < 1:
        raise ValueError("need 1 <= stride <= size and max_unit_chars >= 1")
    units = [
        piece
        for start, end in split_sentences(text)
        for piece in _pieces(text, start, end, max_unit_chars)
    ]
    out: dict[str, None] = {}
    for i in range(0, len(units), stride):
        last = min(i + size, len(units)) - 1
        out[text[units[i][0] : units[last][1]]] = None
        if last == len(units) - 1:
            break
    out.pop(text.strip(), None)
    return list(out)


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def rank_windows(claim: str, windows: Sequence[str]) -> list[int]:
    """Indexes of ``windows``, most words shared with ``claim`` first; ties keep their order."""
    wanted = _tokens(claim)
    shared = [len(wanted & _tokens(w)) for w in windows]
    return sorted(range(len(windows)), key=lambda i: -shared[i])
