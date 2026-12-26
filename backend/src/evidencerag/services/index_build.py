"""Index-build service (ADR-0027): idempotent, immutable builds.

Tx A inserts the build and its membership and takes a session advisory lock (the "live
builder" marker). Embedding runs with no transaction open; the cache commits on its own.
Tx B writes chunks, verifies every chunk has a vector, and flips ready (+ activates) atomically.

The chunker is injected (``ChunkerSpec``); this module never implements chunking.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from uuid import UUID

import anyio.to_thread
from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.environment import library_versions
from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage import embeddings as embeddings_repo
from evidencerag.adapters.storage import index_builds as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import (
    BuildStatus,
    ChunkerSpec,
    EmbedderIdentity,
    IndexBuild,
    Tokenizer,
    config_hash,
    doc_set_hash,
)
from evidencerag.services.errors import (
    BuildNotFound,
    BuildNotReady,
    CollectionEmpty,
    CollectionNotFound,
    DailyLimit,
    IndexBuildFailed,
)

logger = logging.getLogger(__name__)
Conn = AsyncConnection[TupleRow]
EMBED_BATCH = 64


@dataclass(frozen=True, slots=True, kw_only=True)
class Throttle:
    """The public demo's rules for embedding (ADR-0069 §5, §6)."""

    batch: int
    pace: Callable[[int], Awaitable[None]]  # returns when that many more may be sent
    # Counts the passages that are not in the cache; raises DailyLimit.
    charge: Callable[[Conn, int], Awaitable[None]]


@dataclass(frozen=True, slots=True, kw_only=True)
class BuildOutcome:
    build: IndexBuild
    created: bool  # False: an existing build with this identity was returned
    chunks: int
    embedded: int  # distinct texts that reached the model
    cache_hits: int  # distinct texts already in the cache


def embedder_identity(embedder: CachedEmbedder) -> EmbedderIdentity:
    return EmbedderIdentity(
        model=embedder.model_id,
        revision=embedder.revision,
        query_prefix=embedder.prefixes["query"],
        passage_prefix=embedder.prefixes["passage"],
        max_seq_length=embedder.max_seq_length,
        dim=embedder.dim,
    )


async def build_index(
    pool: Pool,
    *,
    collection_id: UUID,
    chunker: ChunkerSpec,
    tokenizer: Tokenizer,
    embedder: CachedEmbedder,
    activate: bool,
    on_started: Callable[[IndexBuild], None] | None = None,
    throttle: Throttle | None = None,
) -> BuildOutcome:
    """``on_started`` is called once the build row is known (new, or the existing identity),
    before any embedding work, so a caller can report the id while the build runs."""
    # One dedicated connection for the whole build: the advisory lock is session-level.
    async with pool.connection() as conn:
        await conn.set_autocommit(True)  # no idle-in-transaction while embedding
        try:
            return await _build(
                conn, collection_id, chunker, tokenizer, embedder, activate, on_started, throttle
            )
        finally:
            try:
                await repo.unlock_all(conn)
                await conn.set_autocommit(False)
            except BaseException:
                await conn.close()  # a session lock must never go back to the pool


async def activate_build(pool: Pool, *, collection_id: UUID, build_id: UUID) -> None:
    async with pool.connection() as conn, conn.transaction():
        await _activate(conn, collection_id=collection_id, build_id=build_id)


async def _activate(conn: Conn, *, collection_id: UUID, build_id: UUID) -> None:
    try:
        await repo.set_active(conn, collection_id=collection_id, build_id=build_id)
    except repo.BuildNotFoundError as exc:
        raise BuildNotFound(f"Build {build_id} not found in collection {collection_id}") from exc
    except repo.BuildNotReadyError as exc:
        raise BuildNotReady(f"Build {build_id} is not ready") from exc


def _existing(build: IndexBuild) -> BuildOutcome:
    return BuildOutcome(build=build, created=False, chunks=0, embedded=0, cache_hits=0)


async def _build(
    conn: Conn,
    collection_id: UUID,
    chunker: ChunkerSpec,
    tokenizer: Tokenizer,
    embedder: CachedEmbedder,
    activate: bool,
    on_started: Callable[[IndexBuild], None] | None = None,
    throttle: Throttle | None = None,
) -> BuildOutcome:
    def started(b: IndexBuild) -> None:
        if on_started is not None:
            on_started(b)

    if not isinstance(embedder.cache, PgEmbeddingCache):
        # Tx B verifies vectors in the embeddings table, so the cache must be that table.
        raise TypeError("build_index needs a CachedEmbedder over PgEmbeddingCache")
    identity = embedder_identity(embedder)
    cfg_hash = config_hash(chunker, identity)
    build: IndexBuild | None = None
    member_ids: list[DocumentId] = []
    for _attempt in range(2):
        async with conn.transaction():  # Tx A
            if not await collections_repo.exists(conn, collection_id):
                raise CollectionNotFound(f"Collection {collection_id} not found")
            members = await documents_repo.lock_members(conn, collection_id)
            if not members:
                raise CollectionEmpty(f"Collection {collection_id} has no documents")
            member_ids = [m.id for m in members]
            build = await repo.start(
                conn,
                collection_id=collection_id,
                doc_set_hash=doc_set_hash((m.content_hash, m.parser_version) for m in members),
                config_hash=cfg_hash,
                chunker_config=chunker.config(),
                embed_model=identity.model,
                embed_revision=identity.revision,
                environment={"libraries": library_versions()},
            )
            if build.created:
                await repo.add_documents(conn, build.id, member_ids)
                await repo.lock(conn, build.id)
        if build.created:
            started(build)
            break
        if build.status is BuildStatus.READY:
            if activate:
                async with conn.transaction():
                    await _activate(conn, collection_id=collection_id, build_id=build.id)
            started(build)
            return _existing(build)
        if not await repo.try_lock(conn, build.id):
            # A live builder holds it: do not duplicate its work. Re-read, the snapshot is stale.
            current = await repo.get(conn, build.id)
            started(current or build)
            return _existing(current or build)
        # The lock was free: the builder died. Fail the stale row and rebuild once.
        async with conn.transaction():
            await repo.mark_failed_if_building(conn, build.id)
        await repo.unlock_all(conn)
    else:
        raise IndexBuildFailed("Could not take over a stale index build")
    assert build is not None

    try:
        return await _run(
            conn, build, member_ids, chunker, tokenizer, embedder, identity, activate, throttle
        )
    except DailyLimit as exc:  # the person can act on this one: the build keeps the message
        async with conn.transaction():
            await repo.remove_documents(conn, build.id)  # so the files can still be deleted
            await repo.mark_failed_if_building(conn, build.id, error_message=exc.message)
        raise
    except BaseException as exc:
        # Includes cancellation: never strand a row in 'building'. Shield the cleanup.
        with anyio.CancelScope(shield=True):
            try:
                async with conn.transaction():
                    await repo.mark_failed_if_building(conn, build.id)
            except BaseException:
                await conn.close()
        if isinstance(exc, Exception):
            logger.exception("index build %s failed", build.id)
            raise IndexBuildFailed("Index build failed") from exc
        raise


async def _chunk_document(
    tokenizer: Tokenizer,
    chunker: ChunkerSpec,
    doc_id: DocumentId,
    text: str,
    sections: Sequence[Section],
) -> list[Chunk]:
    def work() -> list[Chunk]:
        tokens = tokenizer.token_spans(text)
        return chunker.fn(document_id=doc_id, text=text, sections=sections, tokens=tokens)

    chunks = await anyio.to_thread.run_sync(work)
    for chunk in chunks:
        if chunk.document_id != doc_id or text[chunk.start : chunk.end] != chunk.text:
            raise ValueError(f"chunk {chunk.ord} of document {doc_id} does not match its span")
    return chunks


async def _run(
    conn: Conn,
    build: IndexBuild,
    member_ids: Sequence[DocumentId],
    chunker: ChunkerSpec,
    tokenizer: Tokenizer,
    embedder: CachedEmbedder,
    identity: EmbedderIdentity,
    activate: bool,
    throttle: Throttle | None,
) -> BuildOutcome:
    await embeddings_repo.lock_shared(conn)  # no cached vector is deleted under this build
    all_chunks: list[tuple[Chunk, str]] = []
    texts_by_hash: dict[str, str] = {}
    for doc_id in member_ids:  # autocommit: no transaction is held open here
        loaded = await documents_repo.get_text_and_sections(conn, doc_id)
        if loaded is None:
            raise LookupError(f"document {doc_id} vanished")
        text, sections = loaded
        for chunk in await _chunk_document(tokenizer, chunker, doc_id, text, sections):
            h = embedder.passage_text_hash(chunk.text)
            texts_by_hash.setdefault(h, chunk.text)
            all_chunks.append((chunk, h))

    missing = await embeddings_repo.missing(
        conn, model=identity.model, revision=identity.revision, text_hashes=list(texts_by_hash)
    )
    if throttle is not None and missing:
        async with conn.transaction():
            await throttle.charge(conn, len(missing))
    size = EMBED_BATCH if throttle is None else throttle.batch
    for i in range(0, len(missing), size):
        batch = [texts_by_hash[h] for h in missing[i : i + size]]
        if throttle is not None:
            await throttle.pace(len(batch))
        await embedder.embed_passages(batch)  # the cache commits these rows independently

    async with conn.transaction():  # Tx B
        await chunks_repo.copy_many(conn, build.id, all_chunks)
        absent = await chunks_repo.count_without_embedding(
            conn, build.id, model=identity.model, revision=identity.revision
        )
        if absent:
            raise LookupError(f"{absent} chunks have no embedding")
        await repo.refresh_statistics(conn)
        await repo.mark_ready(conn, build.id)
        if activate:
            await repo.set_active(conn, collection_id=build.collection_id, build_id=build.id)
    final = await repo.get(conn, build.id)
    assert final is not None
    return BuildOutcome(
        build=final,
        created=True,
        chunks=len(all_chunks),
        embedded=len(missing),
        cache_hits=len(texts_by_hash) - len(missing),
    )
