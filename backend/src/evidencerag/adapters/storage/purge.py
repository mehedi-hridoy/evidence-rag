"""SQL that really deletes what visitors and accounts own (ADR-0069 §7). Callers own the
transaction. Operator (NULL) and sample rows are never selected.

Text a visitor adds lives in: collections, documents, chunks (headings), embeddings (vectors of
it), conversations, messages, generations, traces. All of them are deleted here, with the rows
that hang on them. llm_cache holds only evaluation requests, never chat.
"""

from datetime import datetime
from typing import LiteralString
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

Conn = AsyncConnection[TupleRow]

VISITOR_DAYS = 7
ACCOUNT_DAYS = 30
ORPHAN_VECTOR_DAYS = 2

_CUTOFF: LiteralString = (
    "(COALESCE(%(now)s::timestamptz, now()) - make_interval(days => CASE WHEN {t}.owner LIKE 'g:%%'"
    " THEN %(account)s::int ELSE %(visitor)s::int END))"
)
_EXPIRED_CONVERSATION: LiteralString = (
    "v.owner ~ '^[vg]:' AND (v.deleted_at IS NOT NULL OR v.last_activity_at < "
    + _CUTOFF.replace("{t}", "v")
    + ") AND NOT EXISTS (SELECT 1 FROM generations g"
    " WHERE g.conversation_id = v.id AND g.status = 'streaming')"
)
# After the last upload, and only once no chat uses it.
_EXPIRED_COLLECTION: LiteralString = (
    "k.owner ~ '^[vg]:' AND (k.deleted_at IS NOT NULL OR GREATEST(k.created_at,"
    " (SELECT max(d.created_at) FROM documents d WHERE d.collection_id = k.id)) < "
    + _CUTOFF.replace("{t}", "k")
    + ") AND NOT EXISTS (SELECT 1 FROM conversations v WHERE v.collection_id = k.id)"
    " AND NOT EXISTS (SELECT 1 FROM index_builds b"
    " WHERE b.collection_id = k.id AND b.status = 'building')"
)


def _params(now: datetime | None, **more: object) -> dict[str, object]:
    return {"now": now, "visitor": VISITOR_DAYS, "account": ACCOUNT_DAYS, **more}


async def allow_deletes(conn: Conn) -> None:
    """Lets this transaction, and no other, pass the immutability triggers."""
    await conn.execute("SET LOCAL evidencerag.purge = 'on'")


async def expired_conversations(conn: Conn, now: datetime | None) -> list[UUID]:
    cur = await conn.execute(
        "SELECT v.id FROM conversations v WHERE " + _EXPIRED_CONVERSATION, _params(now)
    )
    return [r[0] for r in await cur.fetchall()]


async def expired_collections(conn: Conn, now: datetime | None) -> list[UUID]:
    cur = await conn.execute(
        "SELECT k.id FROM collections k WHERE " + _EXPIRED_COLLECTION, _params(now)
    )
    return [r[0] for r in await cur.fetchall()]


async def purge_conversation(conn: Conn, conversation_id: UUID, now: datetime | None) -> bool:
    """False: no longer expired, or someone is using it right now."""
    lock = await conn.execute(
        "SELECT v.id FROM conversations v WHERE v.id = %(id)s FOR UPDATE SKIP LOCKED",
        {"id": conversation_id},
    )
    if await lock.fetchone() is None:
        return False
    # Checked again under the lock: a message may have arrived since the list was read.
    cur = await conn.execute(
        "SELECT 1 FROM conversations v WHERE v.id = %(id)s AND " + _EXPIRED_CONVERSATION,
        _params(now, id=conversation_id),
    )
    if await cur.fetchone() is None:
        return False
    cur = await conn.execute(
        "SELECT trace_id FROM generations WHERE conversation_id = %s AND trace_id IS NOT NULL",
        (conversation_id,),
    )
    traces = [r[0] for r in await cur.fetchall()]
    for query in (
        "DELETE FROM citations WHERE generation_id IN"
        " (SELECT id FROM generations WHERE conversation_id = %s)",
        "UPDATE messages SET active_generation_id = NULL WHERE conversation_id = %s",
        "DELETE FROM generations WHERE conversation_id = %s",
        "DELETE FROM messages WHERE conversation_id = %s",
    ):
        await conn.execute(query.encode(), (conversation_id,))
    for query in (
        "DELETE FROM llm_calls WHERE trace_id = ANY(%s)",
        "DELETE FROM metric_values WHERE trace_id = ANY(%s)",
        "DELETE FROM golden_drafts WHERE source_trace_id = ANY(%s)",
        "DELETE FROM traces WHERE id = ANY(%s)",
    ):
        await conn.execute(query.encode(), (traces,))
    await conn.execute("DELETE FROM conversations WHERE id = %s", (conversation_id,))
    return True


async def purge_collection(
    conn: Conn, collection_id: UUID, now: datetime | None
) -> list[UUID] | None:
    """The deleted builds' ids, or None: no longer expired, or in use. The caller holds the
    vector lock (``embeddings.try_lock_exclusive``)."""
    lock = await conn.execute(
        "SELECT id FROM collections WHERE id = %s FOR UPDATE SKIP LOCKED", (collection_id,)
    )
    if await lock.fetchone() is None:
        return None
    cur = await conn.execute(
        "SELECT 1 FROM collections k WHERE k.id = %(id)s AND " + _EXPIRED_COLLECTION,
        _params(now, id=collection_id),
    )
    if await cur.fetchone() is None:
        return None
    cur = await conn.execute(
        "SELECT id FROM index_builds WHERE collection_id = %s", (collection_id,)
    )
    builds = [r[0] for r in await cur.fetchall()]
    cur = await conn.execute(
        "SELECT DISTINCT b.embed_model, b.embed_revision, c.text_hash"
        " FROM chunks c JOIN index_builds b ON b.id = c.build_id WHERE b.collection_id = %s",
        (collection_id,),
    )
    vectors = await cur.fetchall()
    await conn.execute(
        "UPDATE collections SET active_build_id = NULL WHERE id = %s", (collection_id,)
    )
    await conn.execute("DELETE FROM chunks WHERE build_id = ANY(%s)", (builds,))
    await conn.execute("DELETE FROM index_build_documents WHERE build_id = ANY(%s)", (builds,))
    await conn.execute("DELETE FROM index_builds WHERE collection_id = %s", (collection_id,))
    await conn.execute("DELETE FROM documents WHERE collection_id = %s", (collection_id,))
    await conn.execute("DELETE FROM collections WHERE id = %s", (collection_id,))
    if vectors:  # kept when a sample or anyone else has the same passage
        await conn.execute(
            "DELETE FROM embeddings e USING unnest(%s::text[], %s::text[], %s::text[])"
            " AS gone(model, revision, text_hash)"
            " WHERE e.model = gone.model AND e.revision = gone.revision"
            " AND e.text_hash = gone.text_hash AND NOT " + _REFERENCED,
            [list(column) for column in zip(*vectors, strict=True)],
        )
    return builds


_REFERENCED: LiteralString = (
    "EXISTS (SELECT 1 FROM chunks c JOIN index_builds b ON b.id = c.build_id"
    " WHERE c.text_hash = e.text_hash AND b.embed_model = e.model"
    " AND b.embed_revision = e.revision)"
)


async def delete_orphan_vectors(conn: Conn, now: datetime | None) -> int:
    """Vectors no chunk uses: what a build that failed half way left behind. The caller holds the
    vector lock."""
    cur = await conn.execute(
        "DELETE FROM embeddings e WHERE e.created_at <"
        " COALESCE(%s::timestamptz, now()) - make_interval(days => %s) AND NOT " + _REFERENCED,
        (now, ORPHAN_VECTOR_DAYS),
    )
    return cur.rowcount


async def hide_all(conn: Conn, owner: str) -> tuple[list[UUID], list[UUID]]:
    """Soft delete everything of ``owner``. Returns the ids of all their collections and of the
    generations still running."""
    await conn.execute(
        "UPDATE collections SET deleted_at = now() WHERE owner = %s AND deleted_at IS NULL",
        (owner,),
    )
    await conn.execute(
        "UPDATE conversations SET deleted_at = now() WHERE owner = %s AND deleted_at IS NULL",
        (owner,),
    )
    cur = await conn.execute("SELECT id FROM collections WHERE owner = %s", (owner,))
    collections = [r[0] for r in await cur.fetchall()]
    cur = await conn.execute(
        "SELECT g.id FROM generations g JOIN conversations v ON v.id = g.conversation_id"
        " WHERE v.owner = %s AND g.status = 'streaming'",
        (owner,),
    )
    return collections, [r[0] for r in await cur.fetchall()]
