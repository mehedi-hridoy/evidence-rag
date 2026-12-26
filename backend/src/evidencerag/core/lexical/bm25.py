"""Okapi BM25 over an in-memory inverted index (ADR-0034). Pure, deterministic.

``idf = ln(1 + (N - df + 0.5) / (df + 0.5))`` (Lucene, never negative);
``score = sum over unique query terms of idf * tf*(k1+1) / (tf + k1*(1 - b + b*dl/avgdl))``.
Query terms are summed in first-occurrence order so the float result is reproducible.
"""

import math
import re
from collections.abc import Sequence

from evidencerag.core.language import has_bengali
from evidencerag.core.lexical.tokenize import tokenize
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.pipeline import Stopwords
from evidencerag.domain.retrieval import Hit

# Words that say nothing about a question's subject.
QUESTION_WORDS = frozenset(
    re.findall(
        r"\S+",
        """what when where which whose who whom how why does did has had have can could would should
        will shall may might must are was were been being you your yours our his her its their they
        them she him this that these those the and but for from with into about any all some many
        much more most not tell say give get got want need know explain please there here then than
        also just i me my we us do am
        কী কি কে কার কাকে কোথায় কখন কবে কেন কীভাবে কিভাবে কেমন কত কতটা কোন কোনটি আমি আমার আমাকে
        তুমি তোমার আপনি আপনার এই সেই ওই এটি এটা এর তার তাদের হয় হয়েছে হয়েছিল ছিল ছিলেন আছে করে
        করা করতে করব করবো বলো বলুন বল দাও দিন সম্পর্কে থেকে জন্য একটি এবং ও না নেই যায় পাওয়া""",
    )
)
_ARITHMETIC = re.compile(r"\d\s*(?:[-+*/×÷^=]|%|percent\b|x\s*\d)")

_NO_PLURAL = frozenset({"https", "news"})


def _stem(word: str) -> str:
    """Bangla words without their usual endings: "সুন্দরবনের" to "সুন্দরবন"."""
    if not has_bengali(word):
        return word
    for ending in ("গুলোর", "গুলো", "দের", "টির", "টি", "ের", "ের", "কে", "তে", "য়", "র", "ে"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def singulars(word: str) -> set[str]:
    """``word`` and what it could be the English plural of: "movies" gives "movie" and "movy". Some
    are no words, so use them only to compare: two words match when their sets meet."""
    out = {word}
    if len(word) < 4 or not word.endswith("s") or word.endswith("ss") or word in _NO_PLURAL:
        return out
    out.add(word[:-1])
    if word.endswith("ies") and len(word) > 4:
        out.add(word[:-3] + "y")
    if len(word) > 4 and word.endswith(("ses", "xes", "zes", "ches", "shes", "oes")):
        out.add(word[:-2])
    return out


class Bm25Index:
    """Immutable after ``build``. k1 and b are query-time parameters."""

    __slots__ = ("_ids", "_lengths", "_postings", "_stopwords", "avgdl", "n_docs")

    def __init__(
        self,
        ids: tuple[ChunkId, ...],
        lengths: tuple[int, ...],
        postings: dict[str, list[tuple[int, int]]],
        stopwords: Stopwords,
    ) -> None:
        self._ids = ids
        self._lengths = lengths
        self._postings = postings
        self._stopwords = stopwords
        self.n_docs = len(ids)
        self.avgdl = sum(lengths) / len(lengths) if lengths else 0.0

    @classmethod
    def build(cls, docs: Sequence[tuple[ChunkId, str]], *, stopwords: Stopwords) -> "Bm25Index":
        """``docs`` in ``(document_id, ord)`` order; input position is the tie-break."""
        postings: dict[str, list[tuple[int, int]]] = {}
        lengths: list[int] = []
        for i, (_, text) in enumerate(docs):
            tokens = tokenize(text, stopwords=stopwords)
            lengths.append(len(tokens))
            counts: dict[str, int] = {}
            for t in tokens:
                counts[t] = counts.get(t, 0) + 1
            for term, tf in counts.items():
                postings.setdefault(term, []).append((i, tf))
        return cls(tuple(c for c, _ in docs), tuple(lengths), postings, stopwords)

    @staticmethod
    def _content_words(text: str) -> set[str]:
        skipped = {t for w in QUESTION_WORDS for t in tokenize(w)}
        return {
            t
            for t in tokenize(text, stopwords="english")
            if t not in skipped
            and not any(c.isdigit() for c in t)
            and len(t) >= (2 if has_bengali(t) else 3)
        }

    def rare_words(self, text: str, *, most: int = 3) -> list[tuple[ChunkId, ...]]:
        """The passages of each content word of ``text`` that at most ``most`` of them hold."""
        out = []
        for word in sorted(self._content_words(text)):
            exact = {i for i, _ in self._postings.get(word, ())}
            found = {i for term in self._forms(word) for i, _ in self._postings[term]}
            for passages in (found, exact):  # "guard" can be rare where "guards" is not
                if 0 < len(passages) <= most:
                    out.append(tuple(self._ids[i] for i in sorted(passages)))
                    break
        return out

    def _forms(self, word: str) -> list[str]:
        if not has_bengali(word):
            ones = singulars(word)
            forms = {o + ending for o in ones for ending in ("", "s", "es")}
            forms |= {o[:-1] + "ies" for o in ones if o.endswith("y")}
            return sorted(t for t in forms if t in self._postings and singulars(t) & ones)
        stem = _stem(word)
        return [term for term in self._postings if term.startswith(stem)]

    def mostly_lacks(self, text: str) -> bool:
        """True when at least half of the content words of ``text`` are in no passage, not even as
        singular or plural. One missing word means little: people say "sun" for "sunlight". One
        mention means a lot: it may be what is asked for (ADR-0074). Without content words
        only plain arithmetic is True."""
        words = self._content_words(text)
        if not words:
            return _ARITHMETIC.search(text) is not None
        return 2 * sum(not self._forms(w) for w in words) >= len(words)

    def search(self, query: str, *, k: int, k1: float = 1.2, b: float = 0.75) -> list[Hit]:
        """Top ``k`` chunks with score > 0: score desc, ties by input position; ranks from 1."""
        if k < 1:
            raise ValueError("k must be >= 1")
        if not k1 > 0:
            raise ValueError("k1 must be > 0")
        if not 0 <= b <= 1:
            raise ValueError("b must be between 0 and 1")
        terms = list(dict.fromkeys(tokenize(query, stopwords=self._stopwords)))
        scores: dict[int, float] = {}
        n = self.n_docs
        for term in terms:
            posting = self._postings.get(term)
            if not posting:
                continue
            df = len(posting)
            idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
            for doc, tf in posting:
                norm = k1 * (1.0 - b + b * self._lengths[doc] / self.avgdl)
                scores[doc] = scores.get(doc, 0.0) + idf * (tf * (k1 + 1.0)) / (tf + norm)
        ranked = sorted(((d, s) for d, s in scores.items() if s > 0), key=lambda x: (-x[1], x[0]))
        return [
            Hit(chunk_id=self._ids[d], rank=i + 1, score=s) for i, (d, s) in enumerate(ranked[:k])
        ]
