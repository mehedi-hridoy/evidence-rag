"""SQL for chunks. Chunk text is not stored: it is documents.text[start:end]."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow
from psycopg.types.json import Jsonb

from evidencerag.core.retrieval.scope import Passage
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.ids import ChunkId, DocumentId, IndexBuildId
from evidencerag.domain.retrieval import ContextChunk, Hit

Conn = AsyncConnection[TupleRow]


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredChunk:
    id: ChunkId
    build_id: IndexBuildId
    document_id: DocumentId
    ord: int
    start: int
    end: int
    token_count: int
    heading_path: tuple[str, ...]
    text_hash: str


async def insert_many(
    conn: Conn, build_id: UUID, chunks: Sequence[tuple[Chunk, str]]
) -> list[ChunkId]:
    """Insert (chunk, text_hash) pairs; returns ids in input order."""
    ids: list[ChunkId] = []
    for chunk, text_hash in chunks:
        cur = await conn.execute(
            "INSERT INTO chunks (build_id, document_id, ord, start_char, end_char,"
            " token_count, heading_path, text_hash)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                build_id,
                chunk.document_id,
                chunk.ord,
                chunk.start,
                chunk.end,
                chunk.token_count,
                Jsonb(list(chunk.heading_path)),
                text_hash,
            ),
        )
        row = await cur.fetchone()
        if row is None:
            raise RuntimeError("INSERT ... RETURNING returned no row")
        ids.append(ChunkId(row[0]))
    return ids


async def list_for_build(
    conn: Conn, build_id: UUID, *, after: UUID | None = None, limit: int | None = None
) -> list[StoredChunk]:
    """Chunks of a build in id order (UUIDv7: insertion order); `after` is an exclusive bound."""
    cur = await conn.execute(
        "SELECT id, build_id, document_id, ord, start_char, end_char, token_count,"
        " heading_path, text_hash FROM chunks"
        " WHERE build_id = %s AND (%s::uuid IS NULL OR id > %s) ORDER BY id LIMIT %s",
        (build_id, after, after, limit),
    )
    return [
        StoredChunk(
            id=ChunkId(r[0]),
            build_id=IndexBuildId(r[1]),
            document_id=DocumentId(r[2]),
            ord=r[3],
            start=r[4],
            end=r[5],
            token_count=r[6],
            heading_path=tuple(r[7]),
            text_hash=r[8],
        )
        for r in await cur.fetchall()
    ]


async def copy_many(conn: Conn, build_id: UUID, chunks: Sequence[tuple[Chunk, str]]) -> int:
    """Bulk-insert (chunk, text_hash) pairs with COPY. Returns the number of rows written."""
    async with (
        conn.cursor() as cur,
        cur.copy(
            "COPY chunks (build_id, document_id, ord, start_char, end_char, token_count,"
            " heading_path, text_hash) FROM STDIN"
        ) as copy,
    ):
        for chunk, text_hash in chunks:
            await copy.write_row(
                (
                    build_id,
                    chunk.document_id,
                    chunk.ord,
                    chunk.start,
                    chunk.end,
                    chunk.token_count,
                    json.dumps(list(chunk.heading_path)),
                    text_hash,
                )
            )
    return len(chunks)


async def count_without_embedding(conn: Conn, build_id: UUID, *, model: str, revision: str) -> int:
    """Chunks of the build whose text_hash has no cached vector for (model, revision)."""
    cur = await conn.execute(
        "SELECT count(*) FROM chunks c LEFT JOIN embeddings e"
        " ON e.model = %s AND e.revision = %s AND e.text_hash = c.text_hash"
        " WHERE c.build_id = %s AND e.text_hash IS NULL",
        (model, revision, build_id),
    )
    row = await cur.fetchone()
    return int(row[0]) if row else 0


async def documents_of_build(conn: Conn, build_id: UUID) -> list[tuple[DocumentId, str]]:
    """``(id, filename)`` of the documents that have passages in the build, newest first."""
    cur = await conn.execute(
        "SELECT d.id, d.filename FROM documents d"
        " WHERE d.id IN (SELECT document_id FROM chunks WHERE build_id = %s) ORDER BY d.id DESC",
        (build_id,),
    )
    return [(DocumentId(r[0]), r[1]) for r in await cur.fetchall()]


class PassageRow(NamedTuple):
    id: ChunkId
    token_count: int
    start: int


async def in_reading_order(
    conn: Conn, build_id: UUID, document_ids: Sequence[UUID]
) -> list[PassageRow]:
    """The documents' passages, document by document."""
    cur = await conn.execute(
        "SELECT id, token_count, start_char FROM chunks"
        " WHERE build_id = %s AND document_id = ANY(%s)"
        " ORDER BY document_id, ord",
        (build_id, list(document_ids)),
    )
    return [PassageRow(ChunkId(r[0]), r[1], r[2]) for r in await cur.fetchall()]


async def outline(conn: Conn, build_id: UUID) -> list[Passage]:
    """Every passage of the build in reading order, without its text."""
    cur = await conn.execute(
        "SELECT id, document_id, token_count, heading_path FROM chunks WHERE build_id = %s"
        " ORDER BY document_id, ord",
        (build_id,),
    )
    return [
        Passage(id=ChunkId(r[0]), document=DocumentId(r[1]), tokens=r[2], path=tuple(r[3]))
        for r in await cur.fetchall()
    ]


async def load_context(conn: Conn, hits: Sequence[Hit]) -> list[ContextChunk]:
    """Chunks for ranked hits, in hit order, labelled ``c1..cK`` by position (ADR-0032 §5).

    Text is ``substr(documents.text, start + 1, end - start)``: 1-based and counted in code
    points, so it equals the Python slice ``text[start:end]``.
    """
    if not hits:
        return []
    cur = await conn.execute(
        "SELECT c.id, c.document_id, d.filename, c.heading_path, c.start_char, c.end_char,"
        " c.token_count, substr(d.text || '', c.start_char + 1, c.end_char - c.start_char)"
        " FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.id = ANY(%s)",
        ([h.chunk_id for h in hits],),
    )
    rows = {r[0]: r for r in await cur.fetchall()}
    out: list[ContextChunk] = []
    for i, hit in enumerate(hits):
        r = rows.get(hit.chunk_id)
        if r is None:
            raise LookupError(f"retrieved chunk {hit.chunk_id} is missing from the database")
        out.append(
            ContextChunk(
                marker=f"c{i + 1}",
                chunk_id=ChunkId(r[0]),
                document_id=DocumentId(r[1]),
                filename=r[2],
                heading_path=tuple(r[3]),
                start=r[4],
                end=r[5],
                token_count=r[6],
                rank=hit.rank,
                score=hit.score,
                text=r[7],
            )
        )
    return out
