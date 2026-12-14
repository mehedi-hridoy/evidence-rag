"""Tokenizer for BM25 (ADR-0034). Pure.

NFKC normalise (which also leaves the text NFC), ``casefold``, then maximal runs of Unicode
letters and digits. Combining marks (Mn/Mc, e.g. Bengali vowel signs and the virama) and
ZWJ/ZWNJ stay inside a token, so Bangla words are whole; a token still starts with a letter or
digit, so a stray mark is not a token. ``_`` and every punctuation character (including the
danda U+0964) split, so ``max_length`` gives ``max`` and ``length``. No stemming.

Version 2: marks and ZWJ/ZWNJ kept inside tokens (v1 dropped them and shattered Indic words).
"""

import re
import unicodedata

from evidencerag.domain.pipeline import Stopwords

TOKENIZER_VERSION = 2

# Lucene's English stop set (33 words).
_WORDS = (
    "a an and are as at be but by for if in into is it no not of on or such that the their "
    "then there these they this to was will with"
)
ENGLISH_STOPWORDS: frozenset[str] = frozenset(_WORDS.split(" "))
_JOINERS = frozenset("\u200c\u200d")  # ZWNJ, ZWJ
# Old (v1) pattern, kept as the reference for English-equivalence tests.
_TOKEN_V1 = re.compile(r"[^\W_]+")
_ALNUM = re.compile(r"[^\W_]")


def _inside(ch: str) -> bool:
    """True if ``ch`` may continue a token: letter/digit, combining mark, ZWJ or ZWNJ."""
    return _ALNUM.match(ch) is not None or ch in _JOINERS or unicodedata.category(ch)[0] == "M"


def _split(text: str) -> list[str]:
    tokens: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        if _ALNUM.match(text[i]) is None:
            i += 1
            continue
        j = i + 1
        while j < n and _inside(text[j]):
            j += 1
        tokens.append(text[i:j])
        i = j
    return tokens


def tokenize(text: str, *, stopwords: Stopwords = "none") -> list[str]:
    """Tokens of ``text`` in order (duplicates kept)."""
    if stopwords not in ("none", "english"):
        raise ValueError(f"unknown stopwords option {stopwords!r}")
    tokens = _split(unicodedata.normalize("NFKC", text).casefold())
    if stopwords == "english":
        return [t for t in tokens if t not in ENGLISH_STOPWORDS]
    return tokens
