"""SQL for index_builds and index_build_documents. Callers own the transaction."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow
from psycopg.types.json import Jsonb

from evidencerag.domain.ids import CollectionId, IndexBuildId
from evidencerag.domain.index_build import BuildStatus, IndexBuild

Conn = AsyncConnection[TupleRow]

_COLS = (
    "id",
    "collection_id",
    "doc_set_hash",
    "config_hash",
    "chunker_config",
    "embed_model",
    "embed_revision",
    "status",
    "environment",
    "created_at",
    "finished_at",
    "error_message",
)
_COLUMNS = ", ".join(_COLS)
_COLUMNS_B = ", ".join("b." + c for c in _COLS)


def _to_build(row: TupleRow, *, created: bool = True) -> IndexBuild:
    return IndexBuild(
        id=IndexBuildId(row[0]),
        collection_id=CollectionId(row[1]),
        doc_set_hash=row[2],
        config_hash=row[3],
        chunker_config=row[4],
        embed_model=row[5],
        embed_revision=row[6],
        status=BuildStatus(row[7]),
        environment=row[8],
        created_at=row[9],
        finished_at=row[10],
        created=created,
        error_message=row[11],
    )


async def start(
    conn: Conn,
    *,
    collection_id: UUID,
    doc_set_hash: str,
    config_hash: str,
    chunker_config: dict[str, Any],
    embed_model: str,
    embed_revision: str,
    environment: dict[str, Any],
) -> IndexBuild:
    """Insert a 'building' build, or return the existing non-failed build with this identity."""
    cur = await conn.execute(
        "INSERT INTO index_builds (collection_id, doc_set_hash, config_hash, chunker_config,"
        " embed_model, embed_revision, environment)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (collection_id, doc_set_hash, config_hash) WHERE status <> 'failed'"
        " DO NOTHING RETURNING " + _COLUMNS,
        (
            collection_id,
            doc_set_hash,
            config_hash,
            Jsonb(chunker_config),
            embed_model,
            embed_revision,
            Jsonb(environment),
        ),
    )
    row = await cur.fetchone()
    if row is not None:
        return _to_build(row)
    cur = await conn.execute(
        "SELECT " + _COLUMNS + " FROM index_builds"
        " WHERE collection_id = %s AND doc_set_hash = %s AND config_hash = %s"
        " AND status <> 'failed'",
        (collection_id, doc_set_hash, config_hash),
    )
    existing = await cur.fetchone()
    if existing is None:
        raise RuntimeError("conflicting index build vanished")
    return _to_build(existing, created=False)


async def add_documents(conn: Conn, build_id: UUID, document_ids: Sequence[UUID]) -> None:
    async with conn.cursor() as cur:
        await cur.executemany(
            "INSERT INTO index_build_documents (build_id, document_id, collection_id)"
            " SELECT %s, %s, collection_id FROM index_builds WHERE id = %s",
            [(build_id, d, build_id) for d in document_ids],
        )


async def get(conn: Conn, build_id: UUID) -> IndexBuild | None:
    cur = await conn.execute("SELECT " + _COLUMNS + " FROM index_builds WHERE id = %s", (build_id,))
    row = await cur.fetchone()
    return None if row is None else _to_build(row)


async def document_ids(conn: Conn, build_id: UUID) -> list[UUID]:
    cur = await conn.execute(
        "SELECT document_id FROM index_build_documents WHERE build_id = %s ORDER BY document_id",
        (build_id,),
    )
    return [row[0] for row in await cur.fetchall()]


async def _finish(conn: Conn, build_id: UUID, status: BuildStatus) -> None:
    cur = await conn.execute(
        "UPDATE index_builds SET status = %s, finished_at = NOW() WHERE id = %s",
        (status.value, build_id),
    )
    if cur.rowcount != 1:
        raise LookupError(f"index build {build_id} not found")


async def refresh_statistics(conn: Conn) -> None:
    """ANALYZE the tables vector search joins. Without statistics (a fresh database, or before
    autovacuum notices a big build) Postgres picks a nested loop: 1.8 s instead of 6 ms for 3,000
    chunks (#214). It also counts rows the current transaction inserted."""
    await conn.execute("ANALYZE chunks, embeddings")


async def mark_ready(conn: Conn, build_id: UUID) -> None:
    await _finish(conn, build_id, BuildStatus.READY)


async def mark_failed(conn: Conn, build_id: UUID) -> None:
    await _finish(conn, build_id, BuildStatus.FAILED)


class BuildNotFoundError(LookupError):
    """No such build in that collection."""


class BuildNotReadyError(ValueError):
    """The build exists but is not 'ready'."""


async def set_active(conn: Conn, *, collection_id: UUID, build_id: UUID | None) -> None:
    """Point the collection at a ready build of the same collection (None clears it).

    The only activation path: one UPDATE guarded on status='ready', so it cannot race with
    the status flip.
    """
    if build_id is None:
        cur = await conn.execute(
            "UPDATE collections SET active_build_id = NULL WHERE id = %s", (collection_id,)
        )
        if cur.rowcount != 1:
            raise LookupError(f"collection {collection_id} not found")
        return
    cur = await conn.execute(
        "UPDATE collections c SET active_build_id = b.id FROM index_builds b"
        " WHERE c.id = %s AND b.id = %s AND b.collection_id = c.id AND b.status = 'ready'",
        (collection_id, build_id),
    )
    if cur.rowcount == 1:
        return
    cur = await conn.execute(
        "SELECT 1 FROM index_builds WHERE id = %s AND collection_id = %s",
        (build_id, collection_id),
    )
    if await cur.fetchone() is None:
        raise BuildNotFoundError(f"build {build_id} not found in collection {collection_id}")
    raise BuildNotReadyError(f"build {build_id} is not ready")


async def get_active(conn: Conn, collection_id: UUID) -> IndexBuild | None:
    cur = await conn.execute(
        "SELECT " + _COLUMNS_B + " FROM collections c"
        " JOIN index_builds b ON b.id = c.active_build_id WHERE c.id = %s",
        (collection_id,),
    )
    row = await cur.fetchone()
    return None if row is None else _to_build(row)


async def lock(conn: Conn, build_id: UUID) -> None:
    """Session-level advisory lock marking this connection as the live builder."""
    await conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (str(build_id),))


async def try_lock(conn: Conn, build_id: UUID) -> bool:
    cur = await conn.execute(
        "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (str(build_id),)
    )
    row = await cur.fetchone()
    return bool(row and row[0])


async def unlock_all(conn: Conn) -> None:
    await conn.execute("SELECT pg_advisory_unlock_all()")


async def mark_failed_if_building(
    conn: Conn, build_id: UUID, *, error_message: str | None = None
) -> None:
    """``error_message`` is shown to the person: never an exception or a provider's reply."""
    await conn.execute(
        "UPDATE index_builds SET status = 'failed', finished_at = NOW(), error_message = %s"
        " WHERE id = %s AND status = 'building'",
        (error_message, build_id),
    )


async def remove_documents(conn: Conn, build_id: UUID) -> None:
    """Only while 'building' (the trigger enforces it): frees the documents of a refused build."""
    await conn.execute("DELETE FROM index_build_documents WHERE build_id = %s", (build_id,))


async def list_for_collection(conn: Conn, collection_id: UUID, *, limit: int) -> list[IndexBuild]:
    """Newest first (UUIDv7 ids sort by creation time)."""
    cur = await conn.execute(
        "SELECT " + _COLUMNS + " FROM index_builds WHERE collection_id = %s"
        " ORDER BY id DESC LIMIT %s",
        (collection_id, limit),
    )
    return [_to_build(row) for row in await cur.fetchall()]


async def active_build_id(conn: Conn, collection_id: UUID) -> UUID | None:
    cur = await conn.execute(
        "SELECT active_build_id FROM collections WHERE id = %s", (collection_id,)
    )
    row = await cur.fetchone()
    return None if row is None else row[0]


async def fail_orphaned_building(conn: Conn) -> list[UUID]:
    """Fail 'building' rows whose advisory lock is free: no live builder holds them.

    A row held by a live builder in another process is skipped (the try-lock fails).
    Takes session locks on the connection. The caller must run this on an autocommit
    connection (one statement, no transaction), then call ``unlock_all`` and close the
    connection if that fails, so a lock never goes back to the pool.
    """
    cur = await conn.execute(
        "UPDATE index_builds SET status = 'failed', finished_at = NOW()"
        " WHERE status = 'building' AND pg_try_advisory_lock(hashtextextended(id::text, 0))"
        " RETURNING id"
    )
    return [row[0] for row in await cur.fetchall()]
