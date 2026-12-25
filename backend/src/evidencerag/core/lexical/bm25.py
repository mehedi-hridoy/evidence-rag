"""Okapi BM25 over an in-memory inverted index (ADR-0034). Pure, deterministic.

``idf = ln(1 + (N - df + 0.5) / (df + 0.5))`` (Lucene, never negative);
``score = sum over unique query terms of idf * tf*(k1+1) / (tf + k1*(1 - b + b*dl/avgdl))``.
Query terms are summed in first-occurrence order so the float result is reproducible.
"""

import math
from collections.abc import Sequence

from evidencerag.core.lexical.tokenize import tokenize
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.pipeline import Stopwords
from evidencerag.domain.retrieval import Hit

_QUESTION_WORDS = frozenset(
    {"what", "when", "where", "which", "whose", "does", "tell", "about", "please", "could"}
    | {"would", "should", "have", "explain"}
)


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

    def lacks_a_word_of(self, text: str) -> bool:
        """True when a content word of ``text`` (letters only, 4 or more) is hardly in the passages,
        or when it has none. "Hardly": fewer than 1 to 3 passages, growing with their number."""
        enough = min(3, 1 + self.n_docs // 500)
        words = {
            t
            for t in tokenize(text, stopwords="english")
            if len(t) >= 4 and t.isalpha() and t not in _QUESTION_WORDS
        }
        return not words or any(len(self._postings.get(w, ())) < enough for w in words)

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
