"""SQL for the documents table. Callers own the connection and transaction."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow
from psycopg.types.json import Jsonb

from evidencerag.core.language import Language
from evidencerag.domain.document import ParsedDocument, Section
from evidencerag.domain.ids import DocumentId

Conn = AsyncConnection[TupleRow]


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredDocument:
    id: DocumentId
    filename: str
    parser_version: str
    created: bool  # False: an identical file already existed in the collection (ADR-0025)


def sections_to_json(sections: Sequence[Section]) -> list[dict[str, Any]]:
    return [
        {"heading_path": list(s.heading_path), "start": s.start, "end": s.end} for s in sections
    ]


def sections_from_json(raw: Sequence[dict[str, Any]]) -> tuple[Section, ...]:
    return tuple(
        Section(heading_path=tuple(s["heading_path"]), start=s["start"], end=s["end"]) for s in raw
    )


async def insert_or_get(
    conn: Conn,
    *,
    collection_id: UUID,
    filename: str,
    content_hash: str,
    parsed: ParsedDocument,
    language: Language,
) -> StoredDocument:
    cur = await conn.execute(
        "INSERT INTO documents"
        " (collection_id, filename, content_hash, parser_version, text, sections, language)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (collection_id, content_hash) DO NOTHING"
        " RETURNING id",
        (
            collection_id,
            filename,
            content_hash,
            parsed.parser_version,
            parsed.text,
            Jsonb(sections_to_json(parsed.sections)),
            language,
        ),
    )
    row = await cur.fetchone()
    if row is not None:
        return StoredDocument(
            id=DocumentId(row[0]),
            filename=filename,
            parser_version=parsed.parser_version,
            created=True,
        )
    # Conflict: under READ COMMITTED the conflicting row is visible to this statement.
    cur = await conn.execute(
        "SELECT id, filename, parser_version FROM documents"
        " WHERE collection_id = %s AND content_hash = %s",
        (collection_id, content_hash),
    )
    existing = await cur.fetchone()
    if existing is None:
        raise RuntimeError("conflicting document vanished")
    return StoredDocument(
        id=DocumentId(existing[0]),
        filename=existing[1],
        parser_version=existing[2],
        created=False,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class MemberRow:
    id: DocumentId
    content_hash: str
    parser_version: str


async def lock_members(conn: Conn, collection_id: UUID) -> list[MemberRow]:
    """Documents of a collection, share-locked so none can be deleted until the tx ends."""
    cur = await conn.execute(
        "SELECT id, content_hash, parser_version FROM documents"
        " WHERE collection_id = %s ORDER BY id FOR SHARE",
        (collection_id,),
    )
    return [
        MemberRow(id=DocumentId(r[0]), content_hash=r[1], parser_version=r[2])
        for r in await cur.fetchall()
    ]


async def get_text_and_sections(
    conn: Conn, document_id: UUID
) -> tuple[str, tuple[Section, ...]] | None:
    cur = await conn.execute("SELECT text, sections FROM documents WHERE id = %s", (document_id,))
    row = await cur.fetchone()
    if row is None:
        return None
    return row[0], sections_from_json(row[1])


async def get_sections(conn: Conn, document_id: UUID) -> tuple[Section, ...]:
    """Empty when the document is gone."""
    cur = await conn.execute("SELECT sections FROM documents WHERE id = %s", (document_id,))
    row = await cur.fetchone()
    return () if row is None else sections_from_json(row[0])


@dataclass(frozen=True, slots=True, kw_only=True)
class Passage:
    document_id: DocumentId
    filename: str
    start: int
    end: int
    text: str
    before: str
    after: str


async def get_passage(
    conn: Conn, document_id: UUID, start: int, end: int, context_chars: int
) -> Passage | None:
    """``text[start:end]`` plus up to ``context_chars`` of text either side; None if there is
    no such document. Raises ValueError unless ``0 <= start <= end <= len(text)``."""
    if not 0 <= start <= end:
        raise ValueError("passage range is outside the document")
    lo = max(start - context_chars, 0)
    cur = await conn.execute(
        # ``text || ''`` detoasts the whole value first: PostgreSQL 18.2 fails on substr of a
        # compressed multibyte column (tests/integration/test_multibyte_slices.py).
        "SELECT filename, char_length(text), substr(text || '', %s + 1, %s),"
        " substr(text || '', %s + 1, %s), substr(text || '', %s + 1, %s)"
        " FROM documents WHERE id = %s",
        (
            lo,
            start - lo,
            start,
            end - start,
            end,
            context_chars,
            document_id,
        ),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    if end > row[1]:
        raise ValueError("passage range is outside the document")
    return Passage(
        document_id=DocumentId(document_id),
        filename=row[0],
        start=start,
        end=end,
        text=row[3],
        before=row[2],
        after=row[4],
    )


async def delete(conn: Conn, collection_id: UUID, document_id: UUID) -> bool:
    """True if deleted. Raises a FK/Restrict violation if an index build references it."""
    cur = await conn.execute(
        "DELETE FROM documents WHERE id = %s AND collection_id = %s", (document_id, collection_id)
    )
    return cur.rowcount == 1


@dataclass(frozen=True, slots=True, kw_only=True)
class DocumentSummary:
    id: DocumentId
    filename: str
    content_hash: str
    created_at: datetime
    char_count: int  # characters of normalized text
    language: str | None  # "en" | "bn" | "other"; None until backfilled


async def list_for_collection(conn: Conn, collection_id: UUID) -> list[DocumentSummary]:
    """Oldest upload first (UUIDv7 ids sort by creation time)."""
    cur = await conn.execute(
        "SELECT id, filename, content_hash, created_at, char_length(text), language FROM documents"
        " WHERE collection_id = %s ORDER BY id",
        (collection_id,),
    )
    return [
        DocumentSummary(
            id=DocumentId(r[0]),
            filename=r[1],
            content_hash=r[2],
            created_at=r[3],
            char_count=r[4],
            language=r[5],
        )
        for r in await cur.fetchall()
    ]
