"""SQL for conversations. Callers own the connection and transaction."""

from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.domain.conversation import Conversation
from evidencerag.domain.ids import CollectionId, ConversationId, PipelineConfigId

Conn = AsyncConnection[TupleRow]

_COLS = "id, collection_id, pipeline_config_id, title, created_at, last_activity_at"


def _to_conversation(row: TupleRow) -> Conversation:
    return Conversation(
        id=ConversationId(row[0]),
        collection_id=CollectionId(row[1]),
        pipeline_config_id=PipelineConfigId(row[2]),
        title=row[3],
        created_at=row[4],
        last_activity_at=row[5],
    )


async def insert(
    conn: Conn, *, collection_id: UUID, pipeline_config_id: UUID, title: str | None
) -> Conversation:
    cur = await conn.execute(
        "INSERT INTO conversations (collection_id, pipeline_config_id, title)"
        " VALUES (%s, %s, %s) RETURNING " + _COLS,
        (collection_id, pipeline_config_id, title),
    )
    row = await cur.fetchone()
    if row is None:
        raise RuntimeError("INSERT ... RETURNING returned no row")
    return _to_conversation(row)


async def get(conn: Conn, conversation_id: UUID) -> Conversation | None:
    cur = await conn.execute(
        "SELECT " + _COLS + " FROM conversations WHERE id = %s", (conversation_id,)
    )
    row = await cur.fetchone()
    return None if row is None else _to_conversation(row)


async def list_page(
    conn: Conn,
    *,
    after: tuple[datetime, UUID] | None,
    limit: int,
    collection_id: UUID | None = None,
) -> list[Conversation]:
    """Keyset page ordered by ``(last_activity_at DESC, id DESC)``; ``after`` is exclusive."""
    ts, last_id = after if after is not None else (None, None)
    cur = await conn.execute(
        "SELECT " + _COLS + " FROM conversations"
        " WHERE (%s::timestamptz IS NULL OR (last_activity_at, id) < (%s::timestamptz, %s::uuid))"
        " AND (%s::uuid IS NULL OR collection_id = %s)"
        " ORDER BY last_activity_at DESC, id DESC LIMIT %s",
        (ts, ts, last_id, collection_id, collection_id, limit),
    )
    return [_to_conversation(r) for r in await cur.fetchall()]


async def lock(conn: Conn, conversation_id: UUID) -> Conversation | None:
    """Row lock (``FOR UPDATE``) serialising sends to one conversation (ADR-0030 rule 1)."""
    cur = await conn.execute(
        "SELECT " + _COLS + " FROM conversations WHERE id = %s FOR UPDATE", (conversation_id,)
    )
    row = await cur.fetchone()
    return None if row is None else _to_conversation(row)


async def touch(conn: Conn, conversation_id: UUID, *, title: str | None = None) -> None:
    """Bump ``last_activity_at``; set ``title`` only when it is still NULL."""
    await conn.execute(
        "UPDATE conversations SET last_activity_at = clock_timestamp(),"
        " title = COALESCE(title, %s) WHERE id = %s",
        (title, conversation_id),
    )
