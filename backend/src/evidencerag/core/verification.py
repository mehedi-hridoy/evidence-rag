"""Verdict logic over an injected entailment scorer. Pure (ADR-008).

Per claim: no citation marker -> ``uncited``; entailed by any cited chunk -> ``supported``;
else entailed by another retrieved chunk -> ``misattributed``; else ``unsupported``.

A chunk is scored by single sentences, by sentence windows and as a whole, the highest score
winning; a sentence or window score counts only from ``WINDOW_MIN_SCORE`` up (ADR-0052, ADR-0055).
"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from evidencerag.core.claims import parse_citations, resolve, split_sentences, strip_markers
from evidencerag.core.passage_windows import (
    SENTENCES_PER_WINDOW,
    STRIDE,
    passage_windows,
    rank_windows,
)
from evidencerag.domain.answer import is_abstention
from evidencerag.domain.conversation import Citation
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.verification import Claim, Verdict

Entail = Callable[[str, str], float]  # (premise, hypothesis) -> P(entailed) in [0, 1]


@dataclass(frozen=True, slots=True)
class Thresholds:
    supported: float = 0.5  # a cited chunk entails the claim at or above this score
    misattributed: float = 0.5  # likewise for a non-cited retrieved chunk


DEFAULT_THRESHOLDS = Thresholds()

# sentences and windows scored per claim, over all the chunks searched; whole chunks come on top
# (ADR-0052, ADR-0055)
SENTENCE_CAP = 2
CITED_WINDOW_CAP = 6
OTHER_WINDOW_CAP = 4
# many short premises give a wrong claim many chances to pass, so a window must be surer
WINDOW_MIN_SCORE = 0.9


def verdict_json(v: Verdict) -> dict[str, Any]:
    """The persisted / on-the-wire form of one verdict."""
    return {
        "sentence_idx": v.sentence_idx,
        "verdict": v.verdict,
        "chunk_id": None if v.chunk_id is None else str(v.chunk_id),
        "start": v.start,
        "end": v.end,
    }


def apply_verdicts(
    citations: Sequence[Citation], verdicts: Sequence[Verdict]
) -> tuple[Citation, ...]:
    """Stamp each citation row with its sentence's verdict; an ``uncited`` sentence gets one
    sentinel row (``marker=''``, no chunk) so the verdict has a home (ADR-0038 §7)."""
    by_idx = {v.sentence_idx: v for v in verdicts}
    out = [
        replace(c, verdict=by_idx[c.sentence_idx].verdict) if c.sentence_idx in by_idx else c
        for c in citations
    ]
    for v in verdicts:
        if v.verdict == "uncited":
            out.append(
                Citation(
                    sentence_idx=v.sentence_idx,
                    sentence_start=v.start,
                    sentence_end=v.end,
                    marker="",
                    verdict="uncited",
                )
            )
    return tuple(sorted(out, key=lambda c: c.sentence_idx))


def build_claims(text: str, chunks: Sequence[ContextChunk]) -> list[Claim]:
    """One claim per sentence of ``text``, citations resolved against ``chunks``."""
    resolved: list[Citation] = resolve(parse_citations(text), chunks)
    by_sentence: dict[int, list[Citation]] = {}
    for c in resolved:
        by_sentence.setdefault(c.sentence_idx, []).append(c)
    claims: list[Claim] = []
    for idx, (start, end) in enumerate(split_sentences(text)):
        cites = by_sentence.get(idx, [])
        cited: list[ChunkId] = []
        for c in cites:
            if c.chunk_id is not None and c.chunk_id not in cited:
                cited.append(c.chunk_id)
        claim_text = strip_markers(text[start:end])
        if is_abstention(claim_text):  # the abstention is not a claim (ANS-2): no verdict
            continue
        claims.append(
            Claim(
                sentence_idx=idx,
                text=claim_text,
                cited=tuple(cited),
                marker_count=len(cites),
                start=start,
                end=end,
            )
        )
    return claims


def _premises(
    claim: str, ids: Sequence[ChunkId], chunks_by_id: Mapping[ChunkId, str], cap: int
) -> Iterator[tuple[ChunkId, str, float]]:
    """What to score, cheapest and likeliest first, as ``(chunk, premise, lowest score that
    counts)``: up to ``SENTENCE_CAP`` sentences and then up to ``cap`` windows of the chunks in
    ``ids``, each ranked by words shared with the claim, then every whole chunk."""
    present = [(cid, chunks_by_id[cid]) for cid in ids if cid in chunks_by_id]
    seen: set[tuple[ChunkId, str]] = set()  # a one-sentence section is a sentence and a window
    for size, stride, limit in (
        (1, 1, SENTENCE_CAP),
        (SENTENCES_PER_WINDOW, STRIDE, cap),
    ):
        windows = [
            (cid, w)
            for cid, text in present
            for w in passage_windows(text, size=size, stride=stride)
            if size > 1 or any(ch.isalpha() for ch in w)  # a list's "2." is no evidence alone
        ]
        for i in rank_windows(claim, [w for _, w in windows])[:limit]:
            if windows[i] not in seen:
                seen.add(windows[i])
                yield (*windows[i], WINDOW_MIN_SCORE)
    for cid, text in present:
        yield cid, text, 0.0


def _best(
    claim: Claim,
    ids: Sequence[ChunkId],
    chunks_by_id: Mapping[ChunkId, str],
    entail: Entail,
    enough: float,
    cap: int,
) -> tuple[ChunkId | None, float]:
    """The highest score and its chunk (first wins ties), stopping at the first score that
    reaches ``enough``; ``(None, 0.0)`` when there is nothing to score."""
    best_id: ChunkId | None = None
    best = 0.0
    for cid, premise, floor in _premises(claim.text, ids, chunks_by_id, cap):
        score = float(entail(premise, claim.text))
        if score < floor:
            continue
        if best_id is None or score > best:
            best_id, best = cid, score
        if score >= enough:
            break
    return best_id, best


def verify_claims(
    claims: Sequence[Claim],
    chunks_by_id: Mapping[ChunkId, str],
    entail: Entail,
    thresholds: Thresholds = DEFAULT_THRESHOLDS,
) -> list[Verdict]:
    out: list[Verdict] = []
    for claim in claims:
        if claim.marker_count == 0:
            out.append(
                Verdict(
                    sentence_idx=claim.sentence_idx,
                    verdict="uncited",
                    start=claim.start,
                    end=claim.end,
                )
            )
            continue
        cid, score = _best(
            claim, claim.cited, chunks_by_id, entail, thresholds.supported, CITED_WINDOW_CAP
        )
        if cid is not None and score >= thresholds.supported:
            out.append(
                Verdict(
                    sentence_idx=claim.sentence_idx,
                    verdict="supported",
                    chunk_id=cid,
                    score=score,
                    start=claim.start,
                    end=claim.end,
                )
            )
            continue
        others = [c for c in chunks_by_id if c not in claim.cited]
        oid, oscore = _best(
            claim, others, chunks_by_id, entail, thresholds.misattributed, OTHER_WINDOW_CAP
        )
        if oid is not None and oscore >= thresholds.misattributed:
            out.append(
                Verdict(
                    sentence_idx=claim.sentence_idx,
                    verdict="misattributed",
                    chunk_id=oid,
                    score=oscore,
                    start=claim.start,
                    end=claim.end,
                )
            )
        else:
            out.append(
                Verdict(
                    sentence_idx=claim.sentence_idx,
                    verdict="unsupported",
                    score=max(score, oscore),
                    start=claim.start,
                    end=claim.end,
                )
            )
    return out
