from dataclasses import dataclass
from uuid import UUID

import psycopg.errors

from evidencerag.adapters.storage import collections as repo
from evidencerag.adapters.storage.collections import CollectionSummary
from evidencerag.adapters.storage.db import Pool
from evidencerag.domain.collection import Collection
from evidencerag.services.errors import CollectionNotEmpty, CollectionNotFound


@dataclass(frozen=True, slots=True, kw_only=True)
class CollectionPage:
    items: list[CollectionSummary]
    next_after: UUID | None  # pass back as `after` for the next page; None on the last page


async def create_collection(pool: Pool, name: str, *, test_data: bool = False) -> Collection:
    async with pool.connection() as conn:
        return await repo.insert(conn, name, test_data=test_data)


async def rename_collection(pool: Pool, collection_id: UUID, name: str) -> Collection:
    async with pool.connection() as conn:
        collection = await repo.rename(conn, collection_id, name)
    if collection is None:
        raise CollectionNotFound(f"Collection {collection_id} not found")
    return collection


async def delete_collection(pool: Pool, collection_id: UUID) -> None:
    """Delete an empty collection. The RESTRICT foreign key makes this race-free."""
    try:
        async with pool.connection() as conn, conn.transaction():
            deleted = await repo.delete(conn, collection_id)
    except (psycopg.errors.RestrictViolation, psycopg.errors.ForeignKeyViolation) as exc:
        raise CollectionNotEmpty("Collection still has dependent data") from exc
    if not deleted:
        raise CollectionNotFound(f"Collection {collection_id} not found")


async def list_collections(pool: Pool, *, after: UUID | None, limit: int) -> CollectionPage:
    async with pool.connection() as conn:
        rows = await repo.list_page(conn, after=after, limit=limit + 1)
    if len(rows) > limit:
        items = rows[:limit]
        return CollectionPage(items=items, next_after=items[-1].id)
    return CollectionPage(items=rows, next_after=None)
