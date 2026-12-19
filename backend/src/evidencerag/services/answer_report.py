"""Run report block for answer runs (ADR-0040 §10, #139): reads stored answer metrics only."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from evidencerag.adapters.storage import runs_read as read
from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.verification import VERDICT_LABELS

ANSWER_PARAMS_HASH = sha256_hex(canonical_json({}))  # answer metrics have no params
ANSWER_METRIC_KEYS: dict[str, read.MetricKey] = {
    name: (name, ANSWER_PARAMS_HASH) for name in am.ANSWER_METRICS
}


def summarise(items: Sequence[read.AnswerItem]) -> dict[str, Any]:
    """The answer block from per-question stored values. Pure."""
    rows = [
        (bool(i.answerable), bool(i.values[am.ABSTAINED]))
        for i in items
        if i.answerable is not None and i.values.get(am.ABSTAINED) is not None
    ]
    pr = am.abstention_pr(rows)

    def total(name: str) -> int:
        return int(sum(v for i in items if (v := i.values.get(name)) is not None))

    claim_n = sum(1 for i in items if i.values.get(am.CLAIMS_TOTAL) is not None)
    claims = total(am.CLAIMS_TOTAL)
    verdicts: dict[str, Any] = {"n_questions": claim_n, "claims_total": claims}
    for label in VERDICT_LABELS:
        verdicts[label] = total(am.CLAIMS_PREFIX + label)
    verdicts["micro"] = {
        label: (verdicts[label] / claims if claims else None) for label in VERDICT_LABELS
    }
    shares = [
        s / t
        for i in items
        if i.answerable
        and (t := i.values.get(am.CLAIMS_TOTAL))
        and (s := i.values.get(am.CLAIMS_PREFIX + "supported")) is not None
    ]
    verdicts["macro_supported_share"] = {
        "mean": sum(shares) / len(shares) if shares else None,
        "n": len(shares),
    }
    parse = [v for i in items if (v := i.values.get(am.VERIFY_PARSE_ERROR)) is not None]
    return {
        "metric_version": am.ANSWER_METRIC_VERSION,
        "n_items": len(items),
        "abstention": {
            "n": pr.n_unanswerable,
            "n_answerable": pr.n_answerable,
            "tp": pr.tp,
            "fp": pr.fp,
            "fn": pr.fn,
            "precision": pr.precision,
            "recall": pr.recall,
        },
        "verdicts": verdicts,
        "verify_parse_error": {
            "rate": sum(parse) / len(parse) if parse else None,
            "n": len(parse),
        },
        "length_count": sum(1 for i in items if i.finish_reason == "length"),
        "citations": {
            "total": total(am.CITATIONS),
            "unresolved": total(am.CITATIONS_UNRESOLVED),
        },
    }


async def answer_block(conn: read.Conn, row: read.RunRow) -> dict[str, Any] | None:
    """The answer block of an answer run; ``None`` for a retrieval run."""
    if row.mode != "answer":
        return None
    items = await read.answer_items(
        conn,
        UUID(str(row.id)),
        metric_version=am.ANSWER_METRIC_VERSION,
        params_hash=ANSWER_PARAMS_HASH,
    )
    return summarise(items)
