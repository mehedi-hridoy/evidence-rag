from uuid import UUID

import psycopg.errors

from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.services.errors import (
    CollectionNotFound,
    DocumentInUse,
    DocumentNotFound,
    InvalidInput,
)


async def delete_document(pool: Pool, collection_id: UUID, document_id: UUID) -> None:
    """Delete a document unless an index build references it (ON DELETE RESTRICT -> 409)."""
    try:
        async with pool.connection() as conn, conn.transaction():
            # First: a removed collection keeps its documents (ADR-0056).
            if not await collections_repo.exists(conn, collection_id):
                raise CollectionNotFound(f"Collection {collection_id} not found")
            deleted = await repo.delete(conn, collection_id, document_id)
    except (psycopg.errors.RestrictViolation, psycopg.errors.ForeignKeyViolation) as exc:
        raise DocumentInUse("Document is part of an index build") from exc
    if not deleted:
        raise DocumentNotFound(f"Document {document_id} not found")


async def list_documents(pool: Pool, collection_id: UUID) -> list[repo.DocumentSummary]:
    async with pool.connection() as conn:
        if not await collections_repo.exists(conn, collection_id):
            raise CollectionNotFound(f"Collection {collection_id} not found")
        return await repo.list_for_collection(conn, collection_id)


async def get_passage(
    pool: Pool, document_id: UUID, start: int, end: int, context_chars: int
) -> repo.Passage:
    async with pool.connection() as conn:
        try:
            passage = await repo.get_passage(conn, document_id, start, end, context_chars)
        except ValueError as exc:
            raise InvalidInput("Invalid request: start/end (outside_document)") from exc
    if passage is None:
        raise DocumentNotFound(f"Document {document_id} not found")
    return passage
