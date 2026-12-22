"""Snap chunk edges to extended grapheme-cluster boundaries (UAX #29, issue #186).

Tokenizers (e.g. XLM-R sentencepiece) emit spans inside Bangla clusters, so a raw token edge
can fall between a consonant and its vowel sign or right after a hasanta. ``GraphemeSnapper``
moves such an edge to the end of the cluster. Pure and deterministic; uses ``regex`` ``\\X``.

Core-logic waiver: chunking is on the PRD §3 rule 3 core list; the user waived that rule on
2026-12-12, so this module was written by an agent.
"""

from bisect import bisect_left

import regex

_CLUSTER = regex.compile(r"\X")


class GraphemeSnapper:
    """Maps a character offset to the nearest extended grapheme boundary at or after it."""

    def __init__(self, text: str) -> None:
        self._len = len(text)
        # Fast path: plain ASCII without CR has only single-character clusters.
        self._trivial = text.isascii() and "\r" not in text
        self._bounds: list[int] = []
        if not self._trivial:
            self._bounds = [0] + [m.end() for m in _CLUSTER.finditer(text)]

    def forward(self, i: int) -> int:
        """Smallest cluster boundary >= ``i`` (``i`` itself when it is already one)."""
        if self._trivial or i <= 0 or i >= self._len:
            return min(max(i, 0), self._len)
        return self._bounds[bisect_left(self._bounds, i)]

    def backward(self, i: int) -> int:
        """Largest cluster boundary <= ``i``."""
        if self._trivial or i <= 0 or i >= self._len:
            return min(max(i, 0), self._len)
        j = bisect_left(self._bounds, i)
        return i if self._bounds[j] == i else self._bounds[j - 1]

    def snap(self, start: int, end: int) -> tuple[int, int]:
        """Snap both edges forward; never returns an empty span for a non-empty input."""
        s, e = self.forward(start), self.forward(end)
        if s >= e:  # the whole span sits inside one cluster: widen it to that cluster
            s = self.backward(start)
        return s, e
