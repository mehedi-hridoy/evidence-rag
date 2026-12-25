"""SQL for conversations. Callers own the connection and transaction."""

import unicodedata
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.domain.conversation import Conversation
from evidencerag.domain.ids import CollectionId, ConversationId, PipelineConfigId

Conn = AsyncConnection[TupleRow]

_COLS = "id, collection_id, pipeline_config_id, title, created_at, last_activity_at"


_ZERO_WIDTH = "\u200c\u200d"  # ZWNJ, ZWJ
# Both sides of a search are compared in this form (ADR-0049 §7); ``like_patterns`` mirrors it.
_NORM = "translate(lower(normalize({}, NFC)), %s, '')"
_SEARCH = (
    " AND (" + _NORM.format("title") + " LIKE ALL(%s) OR EXISTS (SELECT 1 FROM messages m"
    " LEFT JOIN generations g ON g.id = m.active_generation_id"
    " WHERE m.conversation_id = conversations.id AND "
    + _NORM.format("COALESCE(m.content, g.text)")
    + " LIKE ALL(%s)))"
)


def like_patterns(terms: Sequence[str]) -> list[str]:
    """One ``LIKE`` pattern per term: normalised, ``\\ % _`` taken literally, wrapped in ``%``."""
    patterns = []
    for term in terms:
        t = unicodedata.normalize("NFC", term).lower()
        t = "".join(ch for ch in t if ch not in _ZERO_WIDTH)
        for special in ("\\", "%", "_"):
            t = t.replace(special, "\\" + special)
        patterns.append(f"%{t}%")
    return patterns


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
    conn: Conn,
    *,
    owner: str | None,
    collection_id: UUID,
    pipeline_config_id: UUID,
    title: str | None,
) -> Conversation:
    cur = await conn.execute(
        "INSERT INTO conversations (collection_id, pipeline_config_id, title, owner)"
        " VALUES (%s, %s, %s, %s) RETURNING " + _COLS,
        (collection_id, pipeline_config_id, title, owner),
    )
    row = await cur.fetchone()
    if row is None:
        raise RuntimeError("INSERT ... RETURNING returned no row")
    return _to_conversation(row)


async def get(conn: Conn, conversation_id: UUID) -> Conversation | None:
    cur = await conn.execute(
        "SELECT " + _COLS + " FROM conversations WHERE id = %s AND deleted_at IS NULL",
        (conversation_id,),
    )
    row = await cur.fetchone()
    return None if row is None else _to_conversation(row)


async def list_page(
    conn: Conn,
    *,
    owner: str | None,
    after: tuple[datetime, UUID] | None,
    limit: int,
    collection_id: UUID | None = None,
    patterns: list[str] | None = None,
) -> list[Conversation]:
    """Keyset page ordered by ``(last_activity_at DESC, id DESC)``; ``after`` is exclusive.

    ``patterns`` (from ``like_patterns``) keeps the chats where all of them occur in the title,
    or all in one message (user text, or the shown answer).
    ``owner``: only that owner's chats. None (demo off): all.
    """
    ts, last_id = after if after is not None else (None, None)
    query = (
        "SELECT " + _COLS + " FROM conversations WHERE deleted_at IS NULL"
        # Chats about a test set are not a person's chats (ADR-0058).
        " AND NOT EXISTS (SELECT 1 FROM collections t"
        " WHERE t.id = conversations.collection_id AND t.test_data)"
        " AND (%s::timestamptz IS NULL OR (last_activity_at, id) < (%s::timestamptz, %s::uuid))"
        " AND (%s::uuid IS NULL OR collection_id = %s)"
    )
    params: list[object] = [ts, ts, last_id, collection_id, collection_id]
    if owner is not None:
        # The same rule as ``ownership``: the list must not show a chat that then answers 404.
        query += (
            " AND owner = %s AND EXISTS (SELECT 1 FROM collections s"
            " WHERE s.id = conversations.collection_id AND s.deleted_at IS NULL"
            " AND (s.owner = conversations.owner OR s.owner = 'sample'))"
        )
        params.append(owner)
    if patterns is not None:
        query += _SEARCH
        params += [_ZERO_WIDTH, patterns, _ZERO_WIDTH, patterns]
    query += " ORDER BY last_activity_at DESC, id DESC LIMIT %s"
    cur = await conn.execute(query.encode(), [*params, limit])
    return [_to_conversation(r) for r in await cur.fetchall()]


async def rename(conn: Conn, conversation_id: UUID, title: str) -> Conversation | None:
    """Set the title; ``last_activity_at`` is untouched, so the list does not reorder."""
    cur = await conn.execute(
        "UPDATE conversations SET title = %s WHERE id = %s AND deleted_at IS NULL"
        " RETURNING " + _COLS,
        (title, conversation_id),
    )
    row = await cur.fetchone()
    return None if row is None else _to_conversation(row)


async def soft_delete(conn: Conn, conversation_id: UUID) -> bool:
    """False: no such chat, or already deleted."""
    cur = await conn.execute(
        "UPDATE conversations SET deleted_at = NOW() WHERE id = %s AND deleted_at IS NULL",
        (conversation_id,),
    )
    return cur.rowcount == 1


async def soft_delete_in_collection(conn: Conn, collection_id: UUID) -> list[UUID]:
    """Delete every chat of a collection; returns the generations still running in them."""
    await conn.execute(
        "UPDATE conversations SET deleted_at = NOW()"
        " WHERE collection_id = %s AND deleted_at IS NULL",
        (collection_id,),
    )
    cur = await conn.execute(
        "SELECT g.id FROM generations g JOIN conversations c ON c.id = g.conversation_id"
        " WHERE c.collection_id = %s AND g.status = 'streaming'",
        (collection_id,),
    )
    return [UUID(str(row[0])) for row in await cur.fetchall()]


async def lock(conn: Conn, conversation_id: UUID) -> Conversation | None:
    """Row lock (``FOR UPDATE``) serialising sends to one conversation (ADR-0030 rule 1)."""
    cur = await conn.execute(
        "SELECT " + _COLS + " FROM conversations WHERE id = %s AND deleted_at IS NULL FOR UPDATE",
        (conversation_id,),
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
