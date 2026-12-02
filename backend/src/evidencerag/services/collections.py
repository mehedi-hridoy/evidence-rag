from dataclasses import dataclass
from uuid import UUID

from evidencerag.adapters.storage import collections as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.domain.collection import Collection


@dataclass(frozen=True, slots=True, kw_only=True)
class CollectionPage:
    items: list[Collection]
    next_after: UUID | None  # pass back as `after` for the next page; None on the last page


async def create_collection(pool: Pool, name: str) -> Collection:
    async with pool.connection() as conn:
        return await repo.insert(conn, name)


async def list_collections(pool: Pool, *, after: UUID | None, limit: int) -> CollectionPage:
    async with pool.connection() as conn:
        rows = await repo.list_page(conn, after=after, limit=limit + 1)
    if len(rows) > limit:
        items = rows[:limit]
        return CollectionPage(items=items, next_after=items[-1].id)
    return CollectionPage(items=rows, next_after=None)
