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


async def mark_ready(conn: Conn, build_id: UUID) -> None:
    await _finish(conn, build_id, BuildStatus.READY)


async def mark_failed(conn: Conn, build_id: UUID) -> None:
    await _finish(conn, build_id, BuildStatus.FAILED)


async def set_active(conn: Conn, *, collection_id: UUID, build_id: UUID | None) -> None:
    """Point the collection at a ready build of the same collection (None clears it)."""
    if build_id is not None:
        cur = await conn.execute(
            "SELECT status FROM index_builds WHERE id = %s AND collection_id = %s",
            (build_id, collection_id),
        )
        row = await cur.fetchone()
        if row is None or row[0] != BuildStatus.READY.value:
            raise ValueError("active build must be a ready build of the collection")
    cur = await conn.execute(
        "UPDATE collections SET active_build_id = %s WHERE id = %s", (build_id, collection_id)
    )
    if cur.rowcount != 1:
        raise LookupError(f"collection {collection_id} not found")


async def get_active(conn: Conn, collection_id: UUID) -> IndexBuild | None:
    cur = await conn.execute(
        "SELECT " + _COLUMNS_B + " FROM collections c"
        " JOIN index_builds b ON b.id = c.active_build_id WHERE c.id = %s",
        (collection_id,),
    )
    row = await cur.fetchone()
    return None if row is None else _to_build(row)
