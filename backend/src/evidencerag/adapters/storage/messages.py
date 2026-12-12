"""SQL for messages (ADR-0030). Callers own the transaction."""

from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.storage import generations as gen_repo
from evidencerag.domain.conversation import Citation, Generation, Message, Turn
from evidencerag.domain.ids import ConversationId, MessageId

Conn = AsyncConnection[TupleRow]

_COLS = "id, conversation_id, seq, role, content, created_at"


def _to_message(row: TupleRow) -> Message:
    return Message(
        id=MessageId(row[0]),
        conversation_id=ConversationId(row[1]),
        seq=row[2],
        role=row[3],
        content=row[4],
        created_at=row[5],
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class IdempotentSend:
    user_message: Message
    assistant_message_id: MessageId
    generation_id: UUID | None


async def by_idempotency_key(conn: Conn, conversation_id: UUID, key: str) -> IdempotentSend | None:
    cur = await conn.execute(
        "SELECT u." + ", u.".join(_COLS.split(", ")) + ", a.id, a.active_generation_id"
        " FROM messages u JOIN messages a"
        " ON a.conversation_id = u.conversation_id AND a.seq = u.seq + 1"
        " WHERE u.conversation_id = %s AND u.idempotency_key = %s",
        (conversation_id, key),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return IdempotentSend(
        user_message=_to_message(row[:6]),
        assistant_message_id=MessageId(row[6]),
        generation_id=row[7],
    )


async def next_seq(conn: Conn, conversation_id: UUID) -> int:
    cur = await conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE conversation_id = %s",
        (conversation_id,),
    )
    row = await cur.fetchone()
    assert row is not None
    return int(row[0])


async def insert_user(
    conn: Conn, *, conversation_id: UUID, seq: int, content: str, idempotency_key: str | None
) -> Message:
    cur = await conn.execute(
        "INSERT INTO messages (conversation_id, seq, role, content, idempotency_key)"
        " VALUES (%s, %s, 'user', %s, %s) RETURNING " + _COLS,
        (conversation_id, seq, content, idempotency_key),
    )
    row = await cur.fetchone()
    assert row is not None
    return _to_message(row)


async def insert_assistant(conn: Conn, *, conversation_id: UUID, seq: int) -> MessageId:
    cur = await conn.execute(
        "INSERT INTO messages (conversation_id, seq, role) VALUES (%s, %s, 'assistant')"
        " RETURNING id",
        (conversation_id, seq),
    )
    row = await cur.fetchone()
    assert row is not None
    return MessageId(row[0])


async def set_active_generation(conn: Conn, message_id: UUID, generation_id: UUID) -> None:
    await conn.execute(
        "UPDATE messages SET active_generation_id = %s WHERE id = %s",
        (generation_id, message_id),
    )


async def page_before(
    conn: Conn, conversation_id: UUID, *, before_seq: int | None, limit: int
) -> list[Message]:
    """The newest ``limit`` messages with ``seq < before_seq``, returned in ascending ``seq``.

    Each assistant message carries its active generation and that generation's citations.
    """
    cur = await conn.execute(
        "SELECT " + _COLS + ", active_generation_id FROM messages"
        " WHERE conversation_id = %s AND (%s::int IS NULL OR seq < %s)"
        " ORDER BY seq DESC LIMIT %s",
        (conversation_id, before_seq, before_seq, limit),
    )
    rows = list(await cur.fetchall())
    gen_ids = [r[6] for r in rows if r[6] is not None]
    gens: dict[UUID, Generation] = {}
    cites: dict[UUID, list[Citation]] = defaultdict(list)
    if gen_ids:
        cur = await conn.execute(
            "SELECT " + gen_repo.COLS + " FROM generations WHERE id = ANY(%s)", (gen_ids,)
        )
        gens = {g.id: g for g in (gen_repo.to_generation(r) for r in await cur.fetchall())}
        cur = await conn.execute(
            gen_repo.CITATION_SELECT + " WHERE ci.generation_id = ANY(%s)"
            " ORDER BY ci.sentence_idx, substring(ci.marker from 2)::numeric",
            (gen_ids,),
        )
        for r in await cur.fetchall():
            cites[r[0]].append(gen_repo.to_citation(r))
    out: list[Message] = []
    for r in reversed(rows):
        msg = _to_message(r[:6])
        gen = gens.get(r[6]) if r[6] is not None else None
        out.append(
            Message(
                id=msg.id,
                conversation_id=msg.conversation_id,
                seq=msg.seq,
                role=msg.role,
                content=msg.content,
                created_at=msg.created_at,
                generation=gen,
                citations=tuple(cites[gen.id]) if gen is not None else (),
            )
        )
    return out


async def history(conn: Conn, conversation_id: UUID, *, before_seq: int, limit: int) -> list[Turn]:
    """The newest ``limit`` turns before ``before_seq``: user turns plus the text of completed
    assistant turns. Returned oldest first."""
    cur = await conn.execute(
        "SELECT m.role, COALESCE(m.content, g.text), m.id FROM messages m"
        " LEFT JOIN generations g ON g.id = m.active_generation_id AND g.status = 'completed'"
        " WHERE m.conversation_id = %s AND m.seq < %s"
        " AND (m.role = 'user' OR g.id IS NOT NULL) ORDER BY m.seq DESC LIMIT %s",
        (conversation_id, before_seq, limit),
    )
    return [Turn(role=r[0], text=r[1], id=r[2]) for r in reversed(await cur.fetchall())]
