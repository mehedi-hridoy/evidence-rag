"""SQL for the collections table. Callers own the connection and transaction."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.domain.collection import Collection
from evidencerag.domain.ids import CollectionId

Conn = AsyncConnection[TupleRow]


def _to_collection(row: TupleRow) -> Collection:
    return Collection(id=CollectionId(row[0]), name=row[1], created_at=row[2])


async def insert(
    conn: Conn, name: str, *, owner: str | None, test_data: bool = False
) -> Collection:
    cur = await conn.execute(
        "INSERT INTO collections (name, test_data, owner) VALUES (%s, %s, %s)"
        " RETURNING id, name, created_at",
        (name, test_data, owner),
    )
    row = await cur.fetchone()
    if row is None:
        raise RuntimeError("INSERT ... RETURNING returned no row")
    return _to_collection(row)


async def rename(conn: Conn, collection_id: UUID, name: str) -> Collection | None:
    cur = await conn.execute(
        "UPDATE collections SET name = %s WHERE id = %s AND deleted_at IS NULL"
        " RETURNING id, name, created_at",
        (name, collection_id),
    )
    row = await cur.fetchone()
    return _to_collection(row) if row is not None else None


async def delete(conn: Conn, collection_id: UUID) -> bool:
    """True if a row was deleted. Raises RestrictViolation if documents reference it."""
    cur = await conn.execute(
        "DELETE FROM collections WHERE id = %s AND deleted_at IS NULL", (collection_id,)
    )
    return cur.rowcount == 1


async def soft_delete(conn: Conn, collection_id: UUID) -> bool:
    """Hide a collection with everything in it (ADR-0056). False: no such, or already deleted."""
    cur = await conn.execute(
        "UPDATE collections SET deleted_at = NOW() WHERE id = %s AND deleted_at IS NULL",
        (collection_id,),
    )
    return cur.rowcount == 1


async def exists(conn: Conn, collection_id: UUID, *, lock: bool = False) -> bool:
    """``lock`` holds off a soft delete until the caller's transaction ends."""
    cur = await conn.execute(
        "SELECT 1 FROM collections WHERE id = %s AND deleted_at IS NULL"
        + (" FOR SHARE" if lock else ""),
        (collection_id,),
    )
    return await cur.fetchone() is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class CollectionSummary:
    id: CollectionId
    name: str
    created_at: datetime
    document_count: int
    active_build_id: UUID | None
    test_data: bool
    sample: bool  # shared by all visitors of the public demo (ADR-0069)


_SUMMARY_SQL = (
    "SELECT c.id, c.name, c.created_at, c.active_build_id,"
    " (SELECT count(*) FROM documents d WHERE d.collection_id = c.id), c.test_data,"
    " c.owner IS NOT DISTINCT FROM 'sample'"
    " FROM collections c WHERE c.deleted_at IS NULL"
)


def _to_summary(row: TupleRow) -> CollectionSummary:
    return CollectionSummary(
        id=CollectionId(row[0]),
        name=row[1],
        created_at=row[2],
        active_build_id=row[3],
        document_count=row[4],
        test_data=row[5],
        sample=row[6],
    )


async def list_page(
    conn: Conn, *, owner: str | None, after: UUID | None, limit: int
) -> list[CollectionSummary]:
    """Newest first (UUIDv7 ids sort by creation time); `after` is an exclusive keyset bound.

    ``owner``: only that owner's collections and the samples. None (demo off): all.
    """
    query = _SUMMARY_SQL
    params: list[object] = []
    if owner is not None:
        query += " AND (c.owner = %s OR c.owner = 'sample')"
        params.append(owner)
    if after is not None:
        query += " AND c.id < %s"
        params.append(after)
    query += " ORDER BY c.id DESC LIMIT %s"
    cur = await conn.execute(query.encode(), [*params, limit])
    return [_to_summary(row) for row in await cur.fetchall()]


async def get_by_name(conn: Conn, name: str) -> Collection | None:
    """The operator's (or sample) oldest collection with this name; never a visitor's."""
    cur = await conn.execute(
        "SELECT id, name, created_at FROM collections"
        " WHERE name = %s AND deleted_at IS NULL AND (owner IS NULL OR owner = 'sample')"
        " ORDER BY id LIMIT 1",
        (name,),
    )
    row = await cur.fetchone()
    return _to_collection(row) if row is not None else None


async def set_sample(conn: Conn, collection_id: UUID, *, sample: bool) -> bool:
    """False: no such collection, or it belongs to a visitor or account."""
    cur = await conn.execute(
        "UPDATE collections SET owner = %s WHERE id = %s AND deleted_at IS NULL"
        " AND (owner IS NULL OR owner = 'sample')",
        ("sample" if sample else None, collection_id),
    )
    return cur.rowcount == 1
