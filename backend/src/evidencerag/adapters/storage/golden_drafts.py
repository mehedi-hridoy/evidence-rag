"""SQL for golden_drafts: a chat trace promoted to a draft golden question (WB-5)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

Conn = AsyncConnection[TupleRow]


@dataclass(frozen=True, slots=True, kw_only=True)
class GoldenDraft:
    id: UUID
    source_trace_id: UUID
    question: str
    original_query: str
    answer: str | None
    status: str
    created_at: datetime
    created: bool


_COLS = "id, source_trace_id, question, original_query, answer, status, created_at"


def _draft(row: TupleRow, *, created: bool) -> GoldenDraft:
    return GoldenDraft(
        id=row[0],
        source_trace_id=row[1],
        question=row[2],
        original_query=row[3],
        answer=row[4],
        status=row[5],
        created_at=row[6],
        created=created,
    )


async def insert_or_get(
    conn: Conn, *, source_trace_id: UUID, question: str, original_query: str, answer: str | None
) -> GoldenDraft:
    """One draft per trace: a second call returns the first (``created`` False)."""
    cur = await conn.execute(
        "INSERT INTO golden_drafts (source_trace_id, question, original_query, answer)"
        " VALUES (%s, %s, %s, %s) ON CONFLICT (source_trace_id) DO NOTHING"
        f" RETURNING {_COLS}",
        (source_trace_id, question, original_query, answer),
    )
    row = await cur.fetchone()
    if row is not None:
        return _draft(row, created=True)
    cur = await conn.execute(
        f"SELECT {_COLS} FROM golden_drafts WHERE source_trace_id = %s", (source_trace_id,)
    )
    existing = await cur.fetchone()
    if existing is None:
        raise RuntimeError("golden draft vanished")
    return _draft(existing, created=False)
