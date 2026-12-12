"""SQL for the collections table. Callers own the connection and transaction."""

from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.domain.collection import Collection
from evidencerag.domain.ids import CollectionId

Conn = AsyncConnection[TupleRow]


def _to_collection(row: TupleRow) -> Collection:
    return Collection(id=CollectionId(row[0]), name=row[1], created_at=row[2])


async def insert(conn: Conn, name: str) -> Collection:
    cur = await conn.execute(
        "INSERT INTO collections (name) VALUES (%s) RETURNING id, name, created_at", (name,)
    )
    row = await cur.fetchone()
    if row is None:
        raise RuntimeError("INSERT ... RETURNING returned no row")
    return _to_collection(row)


async def rename(conn: Conn, collection_id: UUID, name: str) -> Collection | None:
    cur = await conn.execute(
        "UPDATE collections SET name = %s WHERE id = %s RETURNING id, name, created_at",
        (name, collection_id),
    )
    row = await cur.fetchone()
    return _to_collection(row) if row is not None else None


async def delete(conn: Conn, collection_id: UUID) -> bool:
    """True if a row was deleted. Raises RestrictViolation if documents reference it."""
    cur = await conn.execute("DELETE FROM collections WHERE id = %s", (collection_id,))
    return cur.rowcount == 1


async def exists(conn: Conn, collection_id: UUID) -> bool:
    cur = await conn.execute("SELECT 1 FROM collections WHERE id = %s", (collection_id,))
    return await cur.fetchone() is not None


async def list_page(conn: Conn, *, after: UUID | None, limit: int) -> list[Collection]:
    """Newest first (UUIDv7 ids sort by creation time); `after` is an exclusive keyset bound."""
    if after is None:
        cur = await conn.execute(
            "SELECT id, name, created_at FROM collections ORDER BY id DESC LIMIT %s", (limit,)
        )
    else:
        cur = await conn.execute(
            "SELECT id, name, created_at FROM collections WHERE id < %s ORDER BY id DESC LIMIT %s",
            (after, limit),
        )
    return [_to_collection(row) for row in await cur.fetchall()]


async def get_by_name(conn: Conn, name: str) -> Collection | None:
    """The oldest collection with this name (names are not unique)."""
    cur = await conn.execute(
        "SELECT id, name, created_at FROM collections WHERE name = %s ORDER BY id LIMIT 1",
        (name,),
    )
    row = await cur.fetchone()
    return _to_collection(row) if row is not None else None
