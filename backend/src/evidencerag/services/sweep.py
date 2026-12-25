"""Expiry on the public demo (ADR-0069 §7): at start and every hour. Each chat and collection is
deleted in its own transaction, and a failure is logged and leaves the rest of the sweep alone."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from evidencerag.adapters.storage import embeddings as embeddings_repo
from evidencerag.adapters.storage import logins as logins_repo
from evidencerag.adapters.storage import purge as repo
from evidencerag.adapters.storage import usage as usage_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.domain.visitor import Visitor
from evidencerag.services.generations import GenerationRegistry
from evidencerag.services.index_build_jobs import IndexBuildJobs

logger = logging.getLogger(__name__)

INTERVAL_S = 3600.0
# Yesterday and today are kept, so no network address is older than two days.
USAGE_KEPT_DAYS = 1


@dataclass(slots=True)
class SweepReport:
    conversations: int = 0
    collections: int = 0
    failed: int = 0


async def erase(
    pool: Pool, registry: GenerationRegistry, builds: IndexBuildJobs, visitor: Visitor
) -> None:
    """ "Delete my data": hidden at once, deleted by the next sweep. Usage counts stay."""
    async with pool.connection() as conn, conn.transaction():
        if visitor.owner.startswith("g:"):  # an account: every browser is signed out
            for browser in await logins_repo.browsers_of(conn, visitor.owner):
                await logins_repo.move_owned(conn, browser, visitor.owner)
            await logins_repo.delete_account(conn, visitor.owner)
        collections, running = await repo.hide_all(conn, visitor.owner)
    for generation_id in running:
        registry.request_cancel(generation_id)
    for collection_id in collections:
        builds.cancel(collection_id)


async def sweep(
    pool: Pool,
    *,
    now: datetime | None = None,
    on_build_deleted: Callable[[UUID], None] | None = None,
) -> SweepReport:
    """``now`` overrides the database's clock (tests)."""
    report = SweepReport()

    async def conversations() -> None:
        async with pool.connection() as conn:
            expired = await repo.expired_conversations(conn, now)
        for ident in expired:
            try:
                async with pool.connection() as conn, conn.transaction():
                    await repo.allow_deletes(conn)
                    report.conversations += await repo.purge_conversation(conn, ident, now)
            except Exception:
                report.failed += 1
                logger.exception("sweep: conversation %s was not deleted", ident)

    async def collections() -> None:
        async with pool.connection() as conn:
            expired = await repo.expired_collections(conn, now)
        for ident in expired:
            try:
                async with pool.connection() as conn, conn.transaction():
                    # A running build may be counting on a vector this would delete.
                    if not await embeddings_repo.try_lock_exclusive(conn):
                        return
                    await repo.allow_deletes(conn)
                    builds = await repo.purge_collection(conn, ident, now)
                if builds is not None:
                    report.collections += 1
                    for build_id in builds:
                        if on_build_deleted is not None:
                            on_build_deleted(build_id)
            except Exception:
                report.failed += 1
                logger.exception("sweep: collection %s was not deleted", ident)

    async def vectors() -> None:
        async with pool.connection() as conn, conn.transaction():
            if await embeddings_repo.try_lock_exclusive(conn):
                await repo.delete_orphan_vectors(conn, now)

    async def counts() -> None:
        async with pool.connection() as conn, conn.transaction():
            day, _ = await usage_repo.pacific_day(conn, now)
            await usage_repo.delete_before(conn, day - timedelta(days=USAGE_KEPT_DAYS))

    async def logins() -> None:
        async with pool.connection() as conn, conn.transaction():
            await logins_repo.delete_long_ended(conn, now)

    for step in (conversations, collections, vectors, counts, logins):
        try:
            await step()
        except Exception:
            report.failed += 1
            logger.exception("sweep: step %s failed", step.__name__)
    if report.conversations or report.collections or report.failed:
        logger.info(
            "sweep: %d chats and %d collections deleted, %d failures",
            report.conversations,
            report.collections,
            report.failed,
        )
    return report


async def sweep_hourly(pool: Pool, on_build_deleted: Callable[[UUID], None]) -> None:
    while True:
        await sweep(pool, on_build_deleted=on_build_deleted)
        await asyncio.sleep(INTERVAL_S)
