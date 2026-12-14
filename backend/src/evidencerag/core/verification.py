"""Verdict logic over an injected entailment scorer. Pure (ADR-008).

Per claim: no citation marker -> ``uncited``; entailed by any cited chunk -> ``supported``;
else entailed by another retrieved chunk -> ``misattributed``; else ``unsupported``.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from evidencerag.core.claims import parse_citations, resolve, split_sentences, strip_markers
from evidencerag.domain.answer import ABSTAIN_PHRASES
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
        if (
            claim_text in ABSTAIN_PHRASES.values()
        ):  # the abstention is not a claim (ANS-2): no verdict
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


def _best(
    claim: Claim, ids: Sequence[ChunkId], chunks_by_id: Mapping[ChunkId, str], entail: Entail
) -> tuple[ChunkId | None, float]:
    """Highest-scoring chunk among ``ids`` (first wins ties); ``(None, 0.0)`` when none."""
    best_id: ChunkId | None = None
    best = 0.0
    for cid in ids:
        premise = chunks_by_id.get(cid)
        if premise is None:
            continue
        score = float(entail(premise, claim.text))
        if best_id is None or score > best:
            best_id, best = cid, score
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
        cid, score = _best(claim, claim.cited, chunks_by_id, entail)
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
        oid, oscore = _best(claim, others, chunks_by_id, entail)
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
