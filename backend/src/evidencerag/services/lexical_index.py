"""Per-process LRU of BM25 indexes keyed by ``(build_id, stopwords)`` (ADR-0034).

Builds are immutable (ADR-0027), so a cached index is never stale. The index is built on first
use in a worker thread; concurrent callers for one key share a single build.
"""

import asyncio
import logging
import time
from collections import OrderedDict
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.storage import build_content
from evidencerag.core.lexical.bm25 import Bm25Index
from evidencerag.domain.pipeline import Stopwords

logger = logging.getLogger(__name__)
Conn = AsyncConnection[TupleRow]
_Key = tuple[UUID, Stopwords]


class LexicalIndexCache:
    def __init__(self, max_builds: int = 4) -> None:
        if max_builds < 1:
            raise ValueError("max_builds must be >= 1")
        self._max = max_builds
        self._indexes: OrderedDict[_Key, Bm25Index] = OrderedDict()
        self._locks: dict[_Key, asyncio.Lock] = {}

    def discard(self, build_id: UUID) -> None:
        """Forget a deleted build's text."""
        for key in [k for k in self._indexes if k[0] == build_id]:
            del self._indexes[key]

    async def get(self, conn: Conn, build_id: UUID, stopwords: Stopwords) -> Bm25Index:
        key: _Key = (build_id, stopwords)
        index = self._indexes.get(key)
        if index is not None:
            self._indexes.move_to_end(key)
            return index
        lock = self._locks.setdefault(key, asyncio.Lock())
        # Locks live as long as the cache: dropping one under waiters would allow a second build.
        async with lock:
            index = self._indexes.get(key)
            if index is None:
                started = time.perf_counter()
                docs = await build_content.chunk_texts(conn, build_id)
                index = await asyncio.to_thread(Bm25Index.build, docs, stopwords=stopwords)
                logger.info(
                    "bm25 index built build=%s docs=%d in %.2fs",
                    build_id,
                    index.n_docs,
                    time.perf_counter() - started,
                )
                self._indexes[key] = index
                while len(self._indexes) > self._max:
                    self._indexes.popitem(last=False)
            self._indexes.move_to_end(key)
            return index
