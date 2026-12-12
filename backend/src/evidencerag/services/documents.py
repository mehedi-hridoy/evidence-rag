from uuid import UUID

import psycopg.errors

from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.services.errors import CollectionNotFound, DocumentInUse, DocumentNotFound


async def delete_document(pool: Pool, collection_id: UUID, document_id: UUID) -> None:
    """Delete a document unless an index build references it (ON DELETE RESTRICT -> 409)."""
    try:
        async with pool.connection() as conn, conn.transaction():
            deleted = await repo.delete(conn, collection_id, document_id)
            if not deleted and not await collections_repo.exists(conn, collection_id):
                raise CollectionNotFound(f"Collection {collection_id} not found")
    except (psycopg.errors.RestrictViolation, psycopg.errors.ForeignKeyViolation) as exc:
        raise DocumentInUse("Document is part of an index build") from exc
    if not deleted:
        raise DocumentNotFound(f"Document {document_id} not found")


async def list_documents(pool: Pool, collection_id: UUID) -> list[repo.DocumentSummary]:
    async with pool.connection() as conn:
        if not await collections_repo.exists(conn, collection_id):
            raise CollectionNotFound(f"Collection {collection_id} not found")
        return await repo.list_for_collection(conn, collection_id)
