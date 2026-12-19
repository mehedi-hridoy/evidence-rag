"""Answer-level metrics over stored traces (ADR-0040 §10, #139). Pure, no I/O.

Written by an agent under the core-logic waiver of 2026-12-12 (PRD §3 rule 3); the PR says so.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evidencerag.core.claims import parse_citations
from evidencerag.domain.answer import is_abstention as is_abstention  # re-exported, one definition
from evidencerag.domain.verification import VERDICT_LABELS

ANSWER_METRIC_VERSION = 1  # own version: the retrieval ``METRIC_VERSION`` is unrelated

# Per-trace metric names in ``metric_values`` (params ``{}``).
ABSTAINED = "abstained"
CLAIMS_TOTAL = "claims_total"
CLAIMS_PREFIX = "claims_"
VERIFY_PARSE_ERROR = "verify_parse_error"
CITATIONS = "citations"
CITATIONS_UNRESOLVED = "citations_unresolved"
CLAIM_METRICS = (CLAIMS_TOTAL, *(CLAIMS_PREFIX + label for label in VERDICT_LABELS))
ANSWER_METRICS = (ABSTAINED, *CLAIM_METRICS, VERIFY_PARSE_ERROR, CITATIONS, CITATIONS_UNRESOLVED)


@dataclass(frozen=True, slots=True)
class AbstentionPR:
    """Abstention as the positive class, over (answerable, abstained) rows.

    tp = unanswerable and abstained, fp = answerable and abstained,
    fn = unanswerable and answered. ``precision``/``recall`` are None when their denominator
    is 0 (nothing abstained / no unanswerable question), never a silent 0 or 1.
    """

    tp: int
    fp: int
    fn: int
    n_unanswerable: int
    n_answerable: int
    precision: float | None
    recall: float | None

    @property
    def n(self) -> int:
        return self.n_unanswerable + self.n_answerable


def claim_counts(verdicts: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """``{"total": n, "supported": .., "misattributed": .., "unsupported": .., "uncited": ..}``.

    Every label is present (0 when absent); an unknown label raises ``ValueError``.
    """
    out: dict[str, int] = {"total": 0, **dict.fromkeys(VERDICT_LABELS, 0)}
    for v in verdicts:
        label = v["verdict"]
        if label not in VERDICT_LABELS:
            raise ValueError(f"unknown verdict label {label!r}")
        out[label] += 1
        out["total"] += 1
    return out


def citation_counts(text: str, n_context: int) -> tuple[int, int]:
    """``(markers, unresolved)``: ``[cN]`` markers, deduplicated per sentence, and those whose
    N is not in ``1..n_context`` (the answer cites a chunk that was not in its context)."""
    refs = parse_citations(text)
    unresolved = sum(1 for r in refs if not 1 <= int(r.marker[1:]) <= n_context)
    return len(refs), unresolved


def abstention_pr(rows: Sequence[tuple[bool, bool]]) -> AbstentionPR:
    """Abstention precision and recall from ``(answerable, abstained)`` rows."""
    tp = sum(1 for answerable, abstained in rows if not answerable and abstained)
    fp = sum(1 for answerable, abstained in rows if answerable and abstained)
    fn = sum(1 for answerable, abstained in rows if not answerable and not abstained)
    n_un = sum(1 for answerable, _ in rows if not answerable)
    return AbstentionPR(
        tp=tp,
        fp=fp,
        fn=fn,
        n_unanswerable=n_un,
        n_answerable=len(rows) - n_un,
        precision=tp / (tp + fp) if tp + fp else None,
        recall=tp / (tp + fn) if tp + fn else None,
    )


def trace_answer_values(
    *,
    text: str,
    n_context: int,
    verify_present: bool,
    verify_error: str | None,
    verdicts: Sequence[Mapping[str, Any]] | None,
) -> dict[str, float | None]:
    """All per-trace answer values. Claim counts are None without a verify stage, with a
    verify error, or without stored verdicts."""
    markers, unresolved = citation_counts(text, n_context)
    values: dict[str, float | None] = {
        ABSTAINED: float(is_abstention(text)),
        VERIFY_PARSE_ERROR: float(verify_error == "parse_error"),
        CITATIONS: float(markers),
        CITATIONS_UNRESOLVED: float(unresolved),
    }
    have = verify_present and verify_error is None and verdicts is not None
    counts = claim_counts(verdicts) if have and verdicts is not None else None
    values[CLAIMS_TOTAL] = None if counts is None else float(counts["total"])
    for label in VERDICT_LABELS:
        values[CLAIMS_PREFIX + label] = None if counts is None else float(counts[label])
    return values
