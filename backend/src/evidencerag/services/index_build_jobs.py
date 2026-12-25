"""In-process background index builds. A v1 stand-in for ING-6 ingestion jobs (PRD §8).

One build per collection at a time, tracked in memory: a restart forgets running builds
(their rows are failed when the process shuts down cleanly, or taken over later by the
stale-lock logic in ``build_index``).
"""

import asyncio
import logging
from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import index_builds as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.chunking.fixed import FixedChunkerConfig
from evidencerag.core.chunking.structure import StructureChunkerConfig
from evidencerag.core.embedding import Embedder
from evidencerag.domain.index_build import IndexBuild, Tokenizer
from evidencerag.services.chunkers import chunker_spec
from evidencerag.services.errors import BuildInProgress, BuildNotFound, CollectionNotFound
from evidencerag.services.index_build import Throttle, build_index
from evidencerag.services.pacing import PassagePacer
from evidencerag.services.quota import Meter

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildView:
    build: IndexBuild
    active: bool


class IndexBuildJobs:
    def __init__(
        self,
        pool: Pool,
        embedder: Embedder,
        tokenizer: Tokenizer,
        *,
        max_concurrent: int = 1,
        shutdown_grace_s: float = 5.0,
        pacer: PassagePacer | None = None,  # the public demo; None: no throttle
        batch: int = 20,
    ) -> None:
        self._pacer = pacer
        self._batch = batch
        self._pool = pool
        self._max_concurrent = max_concurrent
        self._shutdown_grace_s = shutdown_grace_s
        self._embedder = CachedEmbedder(embedder, PgEmbeddingCache(pool))
        self._tokenizer = tokenizer
        self._running: dict[UUID, asyncio.Task[None]] = {}

    async def start(
        self,
        collection_id: UUID,
        config: FixedChunkerConfig | StructureChunkerConfig,
        *,
        meter: Meter | None = None,
    ) -> BuildView:
        """Start a build and return its row as soon as it exists (status 'building').

        Raises ValueError for an invalid chunk config, BuildInProgress if this collection
        already has a running build, CollectionNotFound / CollectionEmpty from the build.
        """
        chunker = chunker_spec(config)
        existing = self._running.get(collection_id)
        if existing is not None and not existing.done():
            raise BuildInProgress(f"Collection {collection_id} already has a build running")
        # Each build holds a pooled connection for its whole run (plus a second for the
        # embedding cache), so cap concurrency per process; reject rather than queue.
        if sum(1 for t in self._running.values() if not t.done()) >= self._max_concurrent:
            raise BuildInProgress("Too many index builds running; retry when one finishes")
        started: asyncio.Future[IndexBuild] = asyncio.get_running_loop().create_future()

        def on_started(build: IndexBuild) -> None:
            if not started.done():
                started.set_result(build)

        async def charge(conn: AsyncConnection[TupleRow], n: int) -> None:
            if meter is not None:
                await meter.charge(conn, "passages", n)

        throttle = None
        if self._pacer is not None:
            batch = min(self._batch, self._pacer.per_minute)
            throttle = Throttle(batch=batch, pace=self._pacer, charge=charge)

        async def run() -> None:
            try:
                outcome = await build_index(
                    self._pool,
                    collection_id=collection_id,
                    chunker=chunker,
                    tokenizer=self._tokenizer,
                    embedder=self._embedder,
                    activate=True,
                    on_started=on_started,
                    throttle=throttle,
                )
                if not started.done():
                    started.set_result(outcome.build)
                logger.info(
                    "index build %s finished: %s (%d chunks, %d embedded)",
                    outcome.build.id,
                    outcome.build.status.value,
                    outcome.chunks,
                    outcome.embedded,
                )
            except asyncio.CancelledError:
                if not started.done():
                    started.cancel()
                raise
            except Exception as exc:  # build failures are already logged by build_index
                if not started.done():
                    started.set_exception(exc)
                else:
                    logger.error("index build for collection %s failed: %s", collection_id, exc)

        # Registered before any await, so a concurrent start() sees it.
        task = asyncio.create_task(run())
        self._running[collection_id] = task
        task.add_done_callback(lambda t: self._forget(collection_id, t))
        build = await started
        async with self._pool.connection() as conn:
            active = await repo.active_build_id(conn, collection_id)
        return BuildView(build=build, active=build.id == active)

    def cancel(self, collection_id: UUID) -> None:
        """Stop a running build; its row is marked failed."""
        task = self._running.get(collection_id)
        if task is not None:
            task.cancel()

    def _forget(self, collection_id: UUID, task: asyncio.Task[None]) -> None:
        if self._running.get(collection_id) is task:
            del self._running[collection_id]

    async def sweep_orphans(self) -> list[UUID]:
        """Startup: fail 'building' rows left by a dead process (their lock is free)."""
        async with self._pool.connection(timeout=5) as conn:
            await conn.set_autocommit(True)  # one statement, no transaction to roll back
            try:
                failed = await repo.fail_orphaned_building(conn)
            finally:
                try:
                    await repo.unlock_all(conn)
                    await conn.set_autocommit(False)
                except BaseException:
                    await conn.close()  # a session lock must never go back to the pool
        for build_id in failed:
            logger.warning("index build %s was orphaned by a restart; marked failed", build_id)
        return failed

    async def list_builds(self, collection_id: UUID, *, limit: int) -> list[BuildView]:
        async with self._pool.connection() as conn:
            if not await collections_repo.exists(conn, collection_id):
                raise CollectionNotFound(f"Collection {collection_id} not found")
            builds = await repo.list_for_collection(conn, collection_id, limit=limit)
            active = await repo.active_build_id(conn, collection_id)
        return [BuildView(build=b, active=b.id == active) for b in builds]

    async def get_build(self, build_id: UUID) -> BuildView:
        async with self._pool.connection() as conn:
            build = await repo.get(conn, build_id)
            if build is None:
                raise BuildNotFound(f"Build {build_id} not found")
            active = await repo.active_build_id(conn, build.collection_id)
        return BuildView(build=build, active=build.id == active)

    async def shutdown(self) -> None:
        tasks = [t for t in self._running.values() if not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=self._shutdown_grace_s)
            if pending:
                logger.warning("%d index build task(s) did not stop within the grace", len(pending))
