"""Tokenizer for BM25 (ADR-0034). Pure.

NFKC normalise, ``casefold``, then maximal runs of Unicode letters and digits. ``_`` and every
punctuation character split, so ``max_length`` gives ``max`` and ``length``. No stemming.
"""

import re
import unicodedata
from typing import Literal

TOKENIZER_VERSION = 1
Stopwords = Literal["none", "english"]

# Lucene's English stop set (33 words).
_WORDS = (
    "a an and are as at be but by for if in into is it no not of on or such that the their "
    "then there these they this to was will with"
)
ENGLISH_STOPWORDS: frozenset[str] = frozenset(_WORDS.split(" "))
_TOKEN = re.compile(r"[^\W_]+")


def tokenize(text: str, *, stopwords: Stopwords = "none") -> list[str]:
    """Tokens of ``text`` in order (duplicates kept)."""
    if stopwords not in ("none", "english"):
        raise ValueError(f"unknown stopwords option {stopwords!r}")
    tokens = _TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())
    if stopwords == "english":
        return [t for t in tokens if t not in ENGLISH_STOPWORDS]
    return tokens
