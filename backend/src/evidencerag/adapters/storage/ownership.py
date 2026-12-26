"""Whose is it: every id the API takes, traced to the owner of its collection or conversation
(ADR-0069). The one place that knows these paths."""

from typing import LiteralString
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

_COLLECTION: LiteralString = (
    "SELECT c.owner FROM collections c WHERE c.id = %s AND c.deleted_at IS NULL"
)
_DOCUMENT: LiteralString = (
    "SELECT c.owner FROM documents d JOIN collections c ON c.id = d.collection_id"
    " WHERE d.id = %s AND c.deleted_at IS NULL"
)
_BUILD: LiteralString = (
    "SELECT c.owner FROM index_builds b JOIN collections c ON c.id = b.collection_id"
    " WHERE b.id = %s AND c.deleted_at IS NULL"
)
# A chat is its owner's only while they may still read its collection: after `samples unmark` it
# is hidden, and marking the sample again brings it back.
_CHAT_VISIBLE: LiteralString = (
    " JOIN collections c ON c.id = v.collection_id AND c.deleted_at IS NULL"
    " AND (c.owner = v.owner OR c.owner = 'sample')"
)
_CONVERSATION: LiteralString = (
    "SELECT v.owner FROM conversations v"
    + _CHAT_VISIBLE
    + " WHERE v.id = %s AND v.deleted_at IS NULL"
)
_MESSAGE: LiteralString = (
    "SELECT v.owner FROM messages m JOIN conversations v ON v.id = m.conversation_id"
    + _CHAT_VISIBLE
    + " WHERE m.id = %s AND v.deleted_at IS NULL"
)
_GENERATION: LiteralString = (
    "SELECT v.owner FROM generations g JOIN conversations v ON v.id = g.conversation_id"
    + _CHAT_VISIBLE
    + " WHERE g.id = %s AND v.deleted_at IS NULL"
)
# Through the chat, never through the build: all visitors share the build of a sample.
_TRACE: LiteralString = (
    "SELECT v.owner FROM generations g JOIN conversations v ON v.id = g.conversation_id"
    + _CHAT_VISIBLE
    + " WHERE g.trace_id = %s AND v.deleted_at IS NULL"
)

_QUERIES: dict[str, LiteralString] = {
    "collection_id": _COLLECTION,
    "document_id": _DOCUMENT,
    "build_id": _BUILD,
    "conversation_id": _CONVERSATION,
    "message_id": _MESSAGE,
    "assistant_message_id": _MESSAGE,
    "generation_id": _GENERATION,
    "trace_id": _TRACE,
}
ID_PARAMS = frozenset(_QUERIES)


async def owner_of(conn: AsyncConnection[TupleRow], param: str, ident: UUID) -> str | None:
    """None: no such thing, deleted, or the operator's. ``param`` must be in ``ID_PARAMS``."""
    cur = await conn.execute(_QUERIES[param], (ident,))
    row = await cur.fetchone()
    return None if row is None else row[0]
