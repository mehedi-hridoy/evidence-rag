"""Run report block for answer runs (ADR-0040 §10, #139): reads stored answer metrics only."""

from typing import Any
from uuid import UUID

from evidencerag.adapters.storage import runs_read as read
from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.core.evaluation.strata import StratumItem
from evidencerag.domain.canonical import canonical_json, sha256_hex

ANSWER_PARAMS_HASH = sha256_hex(canonical_json({}))  # answer metrics have no params
ANSWER_METRIC_KEYS: dict[str, read.MetricKey] = {
    name: (name, ANSWER_PARAMS_HASH) for name in am.ANSWER_METRICS
}


async def answer_block(
    conn: read.Conn, row: read.RunRow, strata: list[read.StrataRow]
) -> dict[str, Any] | None:
    """The answer block of an answer run; ``None`` for a retrieval run."""
    if row.mode != "answer":
        return None
    items = await read.answer_items(
        conn,
        UUID(str(row.id)),
        metric_version=am.ANSWER_METRIC_VERSION,
        params_hash=ANSWER_PARAMS_HASH,
    )
    labels = {
        r.question_id: StratumItem(
            query_language=r.question_language,
            register=r.question_register,
            evidence_language=r.evidence_language,
            values={},
        )
        for r in strata
    }
    return {**am.summarise(items), "splits": am.answer_splits(items, labels)}
