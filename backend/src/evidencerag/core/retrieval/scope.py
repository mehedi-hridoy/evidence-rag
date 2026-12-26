"""How much to read: a topic can be one mention or a whole chapter (ADR-0070). Pure.

Search by meaning ranks passages one by one and stops at a budget. It misses a word that occurs
once, because one word hardly moves the vector of a passage, and it returns scattered pieces of a
section that is about nothing else. ``choose`` starts from that ranking and corrects both.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from evidencerag.core.lexical.bm25 import QUESTION_WORDS, singulars
from evidencerag.core.lexical.tokenize import tokenize
from evidencerag.domain.ids import ChunkId, DocumentId

Reason = Literal["word", "section", "meaning", "between"]

RARE_SLOTS = 3  # passages a rare word may bring in
WORD_SHARE = 0.25  # of the budget, for all of them; the first one only has to fit
SECTION_SHARE = 0.75  # of the budget: a wrong guess leaves room for the ranking
LOOK = 20  # best passages that vote for a section, but only the best quarter of a small file
VOTES = 3
DENSE = 0.5  # share of a section's passages among them that makes it the topic
GAP = 2  # passages left out between two chosen ones are read too
_PAGE = re.compile(r"Page \d+")
# "Chapter 2: Trojans" is asked for as "trojans"; a title that is a number keeps it.
_NUMBERING = re.compile(r"^(?:chapter|section|part|অধ্যায়)\s+\S+?[:.)]?\s+(?=\S)", re.IGNORECASE)
_ASKING = {"tell", "about", "explain", "describe", "summarise", "summarize", "chapter", "section"}


@dataclass(frozen=True, slots=True, kw_only=True)
class Passage:
    id: ChunkId
    document: DocumentId
    tokens: int
    path: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Chosen:
    id: ChunkId
    reason: Reason


def _section(p: Passage) -> tuple[object, ...] | None:
    path = p.path[:-1] if p.path and _PAGE.fullmatch(p.path[-1]) else p.path
    return (p.document, *path) if path else None


def _content(text: str) -> set[str]:
    return set(tokenize(text, stopwords="english")) - set(QUESTION_WORDS) - _ASKING


def _topic(
    question: str,
    passages: Sequence[Passage],
    at: Mapping[ChunkId, int],
    ranking: Sequence[ChunkId],
) -> set[int]:
    """The passages of the section the question is about, or none. Its title says so, or most of
    the section is among the best matches."""
    asked = {form for word in _content(question) for form in singulars(word)}
    members: dict[tuple[object, ...], set[int]] = {}
    for i, p in enumerate(passages):
        s = _section(p) or ()
        for k in range(2, len(s) + 1):  # a chapter holds its sections
            members.setdefault(s[:k], set()).add(i)
    votes = Counter(
        s[:k]
        for c in ranking[: min(LOOK, len(passages) // 4)]
        for s in (_section(passages[at[c]]) or (),)
        for k in range(2, len(s) + 1)
    )
    best: tuple[tuple[int, int, float], set[int]] = ((0, 0, 0.0), set())
    for s, inside in members.items():
        title, n = _content(_NUMBERING.sub("", str(s[-1]))), votes[s]
        named = len(title) if title and all(singulars(w) & asked for w in title) else 0
        share = n / len(inside)
        if named or (n >= VOTES and share >= DENSE):
            best = max(best, ((named, n, share), inside), key=lambda b: b[0])
    return best[1]


def choose(
    question: str,
    passages: Sequence[Passage],
    ranking: Sequence[ChunkId],
    rare: Sequence[Sequence[ChunkId]],
    *,
    budget: int,
) -> list[Chosen]:
    """``passages`` in reading order, ``ranking`` by meaning, ``rare`` the passages of each rare
    word of the question. The result is most important first and fits ``budget`` tokens."""
    at = {p.id: i for i, p in enumerate(passages)}
    rank = {c: r for r, c in enumerate(ranking)}
    far = len(ranking)
    out: dict[int, Reason] = {}
    spent = 0

    def add(i: int, reason: Reason, limit: float) -> bool:
        nonlocal spent
        if i in out:
            return True
        if spent + passages[i].tokens > limit:
            return False
        out[i] = reason
        spent += passages[i].tokens
        return True

    if ranking:
        add(at[ranking[0]], "meaning", budget)
    counted = Counter(c for word in rare for c in word)
    before = spent
    for c, _ in sorted(counted.items(), key=lambda kv: (-kv[1], rank.get(kv[0], far), at[kv[0]]))[
        :RARE_SLOTS
    ]:
        add(at[c], "word", budget if spent == before else min(budget, before + budget * WORD_SHARE))
    topic = _topic(question, passages, at, ranking)
    for i in sorted(topic, key=lambda i: (rank.get(passages[i].id, far), i)):
        if not add(i, "section", budget * SECTION_SHARE):
            break
    for c in ranking:
        i = at[c]
        near = [j for j in out if j != i and 1 < abs(j - i) <= GAP + 1]
        if not add(i, "meaning", budget):
            break
        for j in near:
            for k in range(min(i, j) + 1, max(i, j)):
                if passages[k].document == passages[i].document == passages[j].document:
                    add(k, "between", budget)
    return [Chosen(passages[i].id, why) for i, why in out.items()]
