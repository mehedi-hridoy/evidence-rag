"""Answer-level metrics over stored traces (ADR-0040 §10, #139). Pure, no I/O.

Written by an agent under the core-logic waiver of 2026-12-12 (PRD §3 rule 3); the PR says so.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from evidencerag.core.claims import parse_citations
from evidencerag.core.evaluation.strata import StratumItem, has_strata, ordered_keys
from evidencerag.domain.answer import is_abstention as is_abstention  # re-exported, one definition
from evidencerag.domain.question import LANGUAGES, REGISTERS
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

# Which way is better, for ``compare``. Metrics absent here have no direction and are refused:
# ``abstained`` is right on unanswerable questions and wrong on answerable ones; ``claims_total``
# and ``citations`` grow with answer length. Claim counts are per-question counts.
ANSWER_METRIC_DIRECTION: dict[str, Literal["higher", "lower"]] = {
    "claims_supported": "higher",
    "claims_misattributed": "lower",
    "claims_unsupported": "lower",
    "claims_uncited": "lower",
    CITATIONS_UNRESOLVED: "lower",
    VERIFY_PARSE_ERROR: "lower",
}
# Metrics whose per-question value is 0/1, so McNemar on "value > 0" is meaningful.
BINARY_ANSWER_METRICS = frozenset({VERIFY_PARSE_ERROR})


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
    n_abstained: int  # tp + fp, the denominator of ``precision``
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
        n_abstained=tp + fp,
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
        # Only answers the verifier actually judged (or failed to parse) count; NULL otherwise,
        # so the ADR-0040 kill criterion (parse_error above ~5%) has the right denominator.
        VERIFY_PARSE_ERROR: (
            float(verify_error == "parse_error")
            if verify_present and verify_error in (None, "parse_error")
            else None
        ),
        CITATIONS: float(markers),
        CITATIONS_UNRESOLVED: float(unresolved),
    }
    have = verify_present and verify_error is None and verdicts is not None
    counts = claim_counts(verdicts) if have and verdicts is not None else None
    values[CLAIMS_TOTAL] = None if counts is None else float(counts["total"])
    for label in VERDICT_LABELS:
        values[CLAIMS_PREFIX + label] = None if counts is None else float(counts[label])
    return values


class AnswerItemLike(Protocol):
    @property
    def question_id(self) -> str: ...
    @property
    def answerable(self) -> bool | None: ...
    @property
    def finish_reason(self) -> str | None: ...
    @property
    def values(self) -> Mapping[str, float | None]: ...


def summarise(items: Sequence[AnswerItemLike]) -> dict[str, Any]:
    """The answer block from per-question stored values: abstention P/R, micro and macro
    verdict shares, parse-error rate, length cut-offs, citations. Pure."""
    rows = [
        (bool(i.answerable), bool(i.values[ABSTAINED]))
        for i in items
        if i.answerable is not None and i.values.get(ABSTAINED) is not None
    ]
    pr = abstention_pr(rows)

    def total(name: str) -> int:
        return int(sum(v for i in items if (v := i.values.get(name)) is not None))

    claim_n = sum(1 for i in items if i.values.get(CLAIMS_TOTAL) is not None)
    claims = total(CLAIMS_TOTAL)
    verdicts: dict[str, Any] = {"n_questions": claim_n, "claims_total": claims}
    for label in VERDICT_LABELS:
        verdicts[label] = total(CLAIMS_PREFIX + label)
    verdicts["micro"] = {
        label: (verdicts[label] / claims if claims else None) for label in VERDICT_LABELS
    }
    shares = [
        s / t
        for i in items
        if i.answerable
        and (t := i.values.get(CLAIMS_TOTAL))
        and (s := i.values.get(CLAIMS_PREFIX + "supported")) is not None
    ]
    verdicts["macro_supported_share"] = {
        "mean": sum(shares) / len(shares) if shares else None,
        "n": len(shares),
    }
    parse = [v for i in items if (v := i.values.get(VERIFY_PARSE_ERROR)) is not None]
    return {
        "metric_version": ANSWER_METRIC_VERSION,
        "n_items": len(items),
        "abstention": {
            "n_unanswerable": pr.n_unanswerable,
            "n_answerable": pr.n_answerable,
            "tp": pr.tp,
            "fp": pr.fp,
            "fn": pr.fn,
            "n_abstained": pr.n_abstained,
            "precision": pr.precision,
            "recall": pr.recall,
        },
        "verdicts": verdicts,
        "verify_parse_error": {
            "rate": sum(parse) / len(parse) if parse else None,
            "n": len(parse),
        },
        "length_count": sum(1 for i in items if i.finish_reason == "length"),
        "citations": {"total": total(CITATIONS), "unresolved": total(CITATIONS_UNRESOLVED)},
    }


def answer_splits(
    items: Sequence[AnswerItemLike], strata: Mapping[str, StratumItem]
) -> dict[str, Any] | None:
    """``summarise`` per query language and per register (ADR-0040 §11, #188). Pure.

    ``strata`` holds the labels of every run item by question id; ``items`` are the done
    ones. None when no item carries a label. A cell's ``n_questions`` counts run items
    of any status and ``n_items`` the done ones. The full grid is returned, empty cells
    included, then labels outside it. ``unlabelled_*`` counts the questions (from either
    input) that have no label for that split and so are in none of its cells.
    """
    if not has_strata(list(strata.values())):
        return None
    ids = set(strata) | {i.question_id for i in items}

    def split(
        name: str, label: Callable[[StratumItem], str | None], grid: Sequence[str]
    ) -> tuple[list[dict[str, Any]], int]:
        labels = {q: label(strata[q]) if q in strata else None for q in ids}
        seen = [(v,) for v in labels.values() if v is not None]
        cells = []
        for (value,) in ordered_keys([(g,) for g in grid], seen):
            block = summarise([i for i in items if labels[i.question_id] == value])
            cells.append(
                {
                    name: value,
                    "n_questions": sum(1 for v in labels.values() if v == value),
                    **{
                        k: block[k]
                        for k in ("n_items", "abstention", "verdicts", "verify_parse_error")
                    },
                }
            )
        return cells, sum(1 for v in labels.values() if v is None)

    languages, no_language = split("language", lambda s: s.query_language, LANGUAGES)
    registers, no_register = split("register", lambda s: s.register, REGISTERS)
    return {
        "by_query_language": languages,
        "by_register": registers,
        "unlabelled_query_language": no_language,
        "unlabelled_register": no_register,
    }
