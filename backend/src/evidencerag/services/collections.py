from dataclasses import dataclass
from uuid import UUID

import psycopg.errors

from evidencerag.adapters.storage import collections as repo
from evidencerag.adapters.storage.collections import CollectionSummary
from evidencerag.adapters.storage.db import Pool
from evidencerag.domain.collection import Collection
from evidencerag.domain.visitor import Visitor
from evidencerag.services.errors import CollectionNotEmpty, CollectionNotFound, InvalidInput
from evidencerag.services.quota import Meter


@dataclass(frozen=True, slots=True, kw_only=True)
class CollectionPage:
    items: list[CollectionSummary]
    next_after: UUID | None  # pass back as `after` for the next page; None on the last page


async def create_collection(
    pool: Pool,
    name: str,
    *,
    visitor: Visitor | None,
    test_data: bool = False,
    meter: Meter | None = None,
) -> Collection:
    owner = None if visitor is None else visitor.owner
    async with pool.connection() as conn, conn.transaction():
        collection = await repo.insert(conn, name, owner=owner, test_data=test_data)
        if meter is not None:
            await meter.charge(conn, "items")
        return collection


async def set_sample(pool: Pool, ref: str, *, sample: bool) -> UUID:
    """Mark or unmark a sample by id or name (ADR-0069 §3). Returns the collection's id."""
    async with pool.connection() as conn, conn.transaction():
        try:
            collection_id = UUID(ref)
        except ValueError:
            found = await repo.get_by_name(conn, ref)
            if found is None:
                raise CollectionNotFound(f"Collection {ref!r} not found") from None
            collection_id = found.id
        if await repo.set_sample(conn, collection_id, sample=sample):
            return collection_id
        if await repo.exists(conn, collection_id):
            raise InvalidInput("That collection belongs to a visitor; it cannot be a sample")
        raise CollectionNotFound(f"Collection {collection_id} not found")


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


async def list_collections(
    pool: Pool, *, visitor: Visitor | None, after: UUID | None, limit: int
) -> CollectionPage:
    owner = None if visitor is None else visitor.owner
    async with pool.connection() as conn:
        rows = await repo.list_page(conn, owner=owner, after=after, limit=limit + 1)
    if len(rows) > limit:
        items = rows[:limit]
        return CollectionPage(items=items, next_after=items[-1].id)
    return CollectionPage(items=rows, next_after=None)
