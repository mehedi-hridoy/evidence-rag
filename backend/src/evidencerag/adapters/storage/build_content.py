"""Read-only lookups over an index build's chunks and documents (used by runs and metrics)."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.domain.ids import ChunkId, DocumentId

Conn = AsyncConnection[TupleRow]


@dataclass(frozen=True, slots=True, kw_only=True)
class ChunkSpan:
    id: ChunkId
    document_id: DocumentId
    start: int
    end: int
    token_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildDocument:
    id: DocumentId
    filename: str
    text: str


async def chunk_spans(conn: Conn, chunk_ids: Sequence[UUID]) -> dict[ChunkId, ChunkSpan]:
    cur = await conn.execute(
        "SELECT id, document_id, start_char, end_char, token_count FROM chunks WHERE id = ANY(%s)",
        (list(chunk_ids),),
    )
    return {
        ChunkId(r[0]): ChunkSpan(
            id=ChunkId(r[0]),
            document_id=DocumentId(r[1]),
            start=r[2],
            end=r[3],
            token_count=r[4],
        )
        for r in await cur.fetchall()
    }


async def build_documents(conn: Conn, build_id: UUID) -> list[BuildDocument]:
    cur = await conn.execute(
        "SELECT d.id, d.filename, d.text FROM documents d"
        " JOIN index_build_documents b ON b.document_id = d.id"
        " WHERE b.build_id = %s ORDER BY d.filename, d.id",
        (build_id,),
    )
    return [
        BuildDocument(id=DocumentId(r[0]), filename=r[1], text=r[2]) for r in await cur.fetchall()
    ]
