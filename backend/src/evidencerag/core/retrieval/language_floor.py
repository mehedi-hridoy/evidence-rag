"""Language floor over a vector ranking (ADR-0048)."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Final

from evidencerag.domain.retrieval import LabelledHit

FLOOR_LANGUAGES: Final = ("en", "bn")


def language_floor(hits: Sequence[LabelledHit], *, every: int, limit: int) -> list[LabelledHit]:
    """The final ranking: score order, except that a missing language is promoted.

    ``hits`` are in score order with unique chunks and must contain at least the best ``limit``
    of each language; only their order is read. At each position that is a multiple of
    ``every``, the best unused hit of a floor language absent from the previous ``every - 1``
    positions is taken, if there is one. Every other position takes the best unused hit.

    Returns at most ``limit`` hits, ranks renumbered from 1, scores and labels unchanged.
    """
    if every < 2:
        raise ValueError("every must be >= 2")
    if limit < 1:
        raise ValueError("limit must be >= 1")
    unused = list(hits)
    out: list[LabelledHit] = []
    while unused and len(out) < limit:
        position = len(out) + 1
        pick = 0
        if position % every == 0:
            present = {h.language for h in out[-(every - 1) :]}
            missing = {language for language in FLOOR_LANGUAGES if language not in present}
            pick = next((i for i, h in enumerate(unused) if h.language in missing), 0)
        chosen = unused.pop(pick)
        out.append(replace(chosen, hit=replace(chosen.hit, rank=position)))
    return out
