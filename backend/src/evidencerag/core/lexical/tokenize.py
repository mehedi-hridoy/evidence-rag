"""Tokenizer for BM25 (ADR-0034). Pure.

NFKC normalise (which also leaves the text NFC), ``casefold``, then maximal runs of Unicode
letters and digits. Combining marks (Mn/Mc, e.g. Bengali vowel signs and the virama) and
ZWJ/ZWNJ stay inside a token, so Bangla words are whole; a token still starts with a letter or
digit, so a stray mark is not a token. ``_`` and every punctuation character (including the
danda U+0964) split, so ``max_length`` gives ``max`` and ``length``. No stemming.

Version 2: marks and ZWJ/ZWNJ kept inside tokens (v1 dropped them and shattered Indic words).
"""

import re
import sys
import unicodedata

from evidencerag.domain.pipeline import Stopwords

TOKENIZER_VERSION = 2

# Lucene's English stop set (33 words).
_WORDS = (
    "a an and are as at be but by for if in into is it no not of on or such that the their "
    "then there these they this to was will with"
)
ENGLISH_STOPWORDS: frozenset[str] = frozenset(_WORDS.split(" "))


def _escape(cp: int) -> str:
    return f"\\U{cp:08x}"


def _build_token_pattern() -> re.Pattern[str]:
    ranges: list[tuple[int, int]] = []
    for cp in range(sys.maxunicode + 1):
        if unicodedata.category(chr(cp))[0] == "M":
            if ranges and ranges[-1][1] == cp - 1:
                ranges[-1] = (ranges[-1][0], cp)
            else:
                ranges.append((cp, cp))
    marks = "".join(
        _escape(lo) if lo == hi else f"{_escape(lo)}-{_escape(hi)}" for lo, hi in ranges
    )
    # A token starts with a letter/digit, then continues over letters/digits, marks, ZWNJ, ZWJ.
    return re.compile(rf"[^\W_](?:[^\W_]|[{marks}\u200c\u200d])*")


# Built once at import from unicodedata, so it follows the running Python's Unicode version.
_TOKEN = _build_token_pattern()


def tokenize(text: str, *, stopwords: Stopwords = "none") -> list[str]:
    """Tokens of ``text`` in order (duplicates kept)."""
    if stopwords not in ("none", "english"):
        raise ValueError(f"unknown stopwords option {stopwords!r}")
    tokens = _TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())
    if stopwords == "english":
        return [t for t in tokens if t not in ENGLISH_STOPWORDS]
    return tokens
