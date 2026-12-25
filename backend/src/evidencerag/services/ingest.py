"""Upload ingestion: parse and hash off the event loop, then store the batch atomically.

PDFs and large text files are read in a worker process. pdfminer is pure Python, so in a thread it
holds the GIL and every other request, including answer streams, slows down by two orders of
magnitude; a process also lets memory and time be capped (ADR-0051).
"""

import hashlib
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal, cast
from uuid import UUID, uuid4

import anyio.to_process
import anyio.to_thread
import psycopg.errors

from evidencerag.adapters.embedders.cache import text_hash
from evidencerag.adapters.parsers.limits import parse_within
from evidencerag.adapters.parsers.pdf import ExtractorFailed
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage import embeddings as embeddings_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.embedding import Embedder
from evidencerag.core.language import Language, text_language
from evidencerag.domain.document import (
    LegacyBangla,
    ParsedDocument,
    Parser,
    ParseRejected,
    Section,
    TooManyPages,
)
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import ChunkerSpec, Tokenizer
from evidencerag.services.errors import (
    CollectionNotFound,
    LegacyBanglaEncoding,
    ParseFailed,
    ParserUnavailable,
    TooLongForDemo,
    UnsupportedMediaType,
    UploadAbandoned,
    UploadTimedOut,
)
from evidencerag.services.parse_queue import ParseQueue, lane_for
from evidencerag.services.quota import Meter, Receipt, too_many_passages

logger = logging.getLogger(__name__)

# Per file, from the moment it reaches a worker. A 914-page book took 144 s on a busy laptop.
PARSE_TIMEOUT_S = 400.0
# Per upload request: waiting for a worker plus reading every file. The CLI has no deadline.
UPLOAD_DEADLINE_S = 480.0
# Ceiling of each worker process: about eight times what a dense 19 MiB PDF needs.
PARSE_MEMORY_BYTES = 1024 * 1024 * 1024


@dataclass(frozen=True, slots=True, kw_only=True)
class IncomingFile:
    filename: str
    data: bytes


@dataclass(frozen=True, slots=True, kw_only=True)
class IngestOutcome:
    id: UUID
    filename: str
    content_hash: str
    parser_version: str
    status: Literal["created", "duplicate"]


@dataclass(frozen=True, slots=True, kw_only=True)
class _Prepared:
    filename: str
    content_hash: str
    parsed: ParsedDocument
    language: Language


# A duplicate or too long file is not counted, unless finding that out kept a reader busy: on a
# slow host a dense PDF takes a minute, and free repeats would block everyone else's uploads.
FREE_READ_S = 10.0

# A passage is at most 500 tokens, but the text between two tokens has no bound of its own, and
# the whole passage is sent to be embedded.
MAX_PASSAGE_CHARS = 8000


@dataclass(frozen=True, slots=True, kw_only=True)
class PassageCap:
    """The most passages one file may make, and one collection may still need in a day, counted as
    a build with these settings would."""

    max_passages: int
    day_limit: int
    chunker: ChunkerSpec
    tokenizer: Tokenizer
    embedder: Embedder

    def _hashes(self, text: str, sections: Sequence[Section]) -> list[tuple[str, int]]:
        """CPU-bound. ``(cache key, characters)`` of every passage."""
        chunks = self.chunker.fn(
            document_id=DocumentId(uuid4()),
            text=text,
            sections=sections,
            tokens=self.tokenizer.token_spans(text),
        )
        return [
            (text_hash(self.embedder.model_input("passage", c.text)), len(c.text)) for c in chunks
        ]

    def check(self, parsed: ParsedDocument) -> set[str]:
        """CPU-bound. The file's passage keys; raises TooLongForDemo."""
        passages = self._hashes(parsed.text, parsed.sections)
        if len(passages) > self.max_passages:
            # About 12 pages of English to 60 passages (ADR-0069).
            pages = max(1, self.max_passages // 5)
            raise TooLongForDemo(
                f"The demo takes files of at most {self.max_passages} passages (about {pages}"
                f" pages); this one has {len(passages)}."
            )
        if any(length > MAX_PASSAGE_CHARS for _, length in passages):
            raise TooLongForDemo(
                f"The demo cannot take this file: more than {MAX_PASSAGE_CHARS:,} characters of"
                " it cannot be split into passages, such as a very long run of spaces."
            )
        return {key for key, _ in passages}

    async def check_day(self, pool: Pool, collection_id: UUID, new: set[str]) -> None:
        """Raises TooLongForDemo if the collection with this file could never be built: its
        passages that have no vector yet are more than one day allows."""
        async with pool.connection() as conn:
            keys = set(new)
            for member in await documents_repo.list_for_collection(conn, collection_id):
                stored = await documents_repo.get_text_and_sections(conn, member.id)
                if stored is not None:
                    hashes = await anyio.to_thread.run_sync(self._hashes, *stored)
                    keys.update(key for key, _ in hashes)
            missing = await embeddings_repo.missing(
                conn,
                model=self.embedder.model_id,
                revision=self.embedder.revision,
                text_hashes=list(keys),
            )
        if len(missing) > self.day_limit and new.intersection(missing):
            raise TooLongForDemo(too_many_passages(len(missing), self.day_limit))


def _suffix(filename: str) -> str:
    return PurePosixPath(filename).suffix.lower()


# The lane slots already bound the workers. anyio's own limiter would also yield to other tasks
# between the warm-up below and the real call, which could then lose its worker to the other lane.
_UNLIMITED = cast(anyio.CapacityLimiter, nullcontext())


async def _in_worker(parser: Parser, data: bytes, memory_bytes: int) -> ParsedDocument:
    """Parse in a worker process that cancellation kills, so no file can keep its slot."""
    # anyio does not kill a worker cancelled before it reports ready, so start (or reuse) one
    # where it cannot be cancelled. The next call takes that same worker without yielding.
    with anyio.CancelScope(shield=True):
        await anyio.to_process.run_sync(abs, 0, limiter=_UNLIMITED)
    return await anyio.to_process.run_sync(
        parse_within,
        parser,
        data,
        memory_bytes,
        cancellable=True,
        limiter=_UNLIMITED,
    )


async def _parse(
    filename: str,
    data: bytes,
    parser: Parser,
    queue: ParseQueue | None = None,
    memory_bytes: int | None = None,
    timeout_s: float | None = None,
) -> ParsedDocument:
    """Run one parser off the event loop and map its failures to service errors."""
    lane = lane_for(filename, len(data))
    too_much_memory = f"Could not parse {filename!r}: file needs too much memory to read"
    try:
        if lane is None:
            return await anyio.to_thread.run_sync(parser, data)
        async with (queue or ParseQueue()).slot(lane):
            with anyio.fail_after(timeout_s or PARSE_TIMEOUT_S):
                return await _in_worker(parser, data, memory_bytes or PARSE_MEMORY_BYTES)
    except LegacyBangla as exc:
        raise LegacyBanglaEncoding(f"Could not parse {filename!r}: {exc}") from exc
    except ParseRejected as exc:
        if isinstance(exc, ExtractorFailed):  # the worker cannot log: its output is discarded
            logger.warning("pdftotext failed (%d byte file): %s", len(data), exc.reason)
        raise ParseFailed(f"Could not parse {filename!r}: {exc}") from exc
    except ValueError as exc:  # parser contract: bad input raises ValueError
        raise ParseFailed(f"Could not parse {filename!r}") from exc
    except TimeoutError as exc:
        raise ParseFailed(
            f"Could not parse {filename!r}: reading it took more than "
            f"{timeout_s or PARSE_TIMEOUT_S:.0f} seconds; split it into smaller files"
        ) from exc
    except MemoryError as exc:  # raised too late in the worker to be turned into a rejection
        raise ParseFailed(too_much_memory) from exc
    except (anyio.BrokenWorkerProcess, OSError) as exc:
        logger.error("parse worker failed (%d bytes, %s lane)", len(data), lane, exc_info=True)
        raise ParserUnavailable(
            f"The server could not read {filename!r} because its file reader stopped; try again"
        ) from exc


async def _unless_abandoned[T](
    work: Callable[[], Awaitable[T]], abandoned: Callable[[], Awaitable[None]] | None
) -> T:
    """Run ``work``, cancelling it if ``abandoned`` returns (the client left) first."""
    if abandoned is None:
        return await work()
    results: list[T] = []
    failures: list[Exception] = []
    async with anyio.create_task_group() as group:

        async def watch() -> None:
            await abandoned()
            group.cancel_scope.cancel()

        group.start_soon(watch)
        try:
            results.append(await work())
        except Exception as exc:  # re-raised below, outside the group, unwrapped
            failures.append(exc)
        group.cancel_scope.cancel()
    if failures:
        raise failures[0]
    if not results:
        raise UploadAbandoned("The client left before the files were read")
    return results[0]


def _describe(file: IncomingFile, parsed: ParsedDocument) -> _Prepared:
    """CPU-bound: runs in a worker thread, with no DB connection held."""
    if "\x00" in parsed.text:
        raise ParseFailed(f"Could not parse {file.filename!r}: text contains NUL")
    return _Prepared(
        filename=file.filename,
        content_hash=hashlib.sha256(file.data).hexdigest(),
        parsed=parsed,
        language=text_language(parsed.text),
    )


async def ingest_documents(
    pool: Pool,
    parsers: Mapping[str, Parser],
    collection_id: UUID,
    files: Sequence[IncomingFile],
    *,
    queue: ParseQueue | None = None,
    abandoned: Callable[[], Awaitable[None]] | None = None,
    deadline_s: float | None = None,
    memory_bytes: int | None = None,
    parse_timeout_s: float | None = None,
    cap: PassageCap | None = None,
    meter: Meter | None = None,
) -> list[IngestOutcome]:
    """Store `files` in one transaction; outcomes are in request order (ADR-0025).

    With a `meter` each file is counted BEFORE it is read, because reading is the cost: given back
    only if it was quickly found to be a duplicate or too long.

    `abandoned` returns when nobody is waiting for the result any more: reading then stops.
    """
    async with pool.connection() as conn:
        if not await collections_repo.exists(conn, collection_id):
            raise CollectionNotFound(f"Collection {collection_id} not found")

    for file in files:
        if _suffix(file.filename) not in parsers:
            raise UnsupportedMediaType(f"Unsupported file type: {file.filename!r}")

    queue = queue or ParseQueue()

    async def read_all() -> list[_Prepared]:
        prepared: list[_Prepared] = []
        for file in files:
            parser = parsers[_suffix(file.filename)]
            try:
                parsed = await _parse(
                    file.filename, file.data, parser, queue, memory_bytes, parse_timeout_s
                )
            except ParseFailed as exc:
                if cap is not None and isinstance(exc.__cause__, TooManyPages):
                    raise TooLongForDemo(
                        f"The demo takes shorter files. This {exc.__cause__}"
                    ) from exc
                raise
            if cap is not None:  # before anything is stored
                keys = await anyio.to_thread.run_sync(cap.check, parsed)
                await cap.check_day(pool, collection_id, keys)
            prepared.append(await anyio.to_thread.run_sync(_describe, file, parsed))
        return prepared

    receipt: Receipt | None = None
    if meter is not None:  # its own transaction: kept whatever happens to the read
        async with pool.connection() as conn, conn.transaction():
            receipt = await meter.charge(conn, "files", len(files))

    started = anyio.current_time()

    def quick() -> bool:
        return anyio.current_time() - started < FREE_READ_S

    try:
        with anyio.fail_after(deadline_s):
            prepared = await _unless_abandoned(read_all, abandoned)
    except TooLongForDemo:
        if meter is not None and receipt is not None and quick():
            async with pool.connection() as conn, conn.transaction():
                await meter.refund(conn, receipt, receipt.n)
        raise
    except TimeoutError as exc:
        raise UploadTimedOut(
            f"Reading the files took more than {deadline_s:.0f} seconds; "
            "upload fewer files at a time or try again"
        ) from exc

    # Insert in content_hash order, one row per distinct hash: concurrent batches then take
    # the unique-index locks in the same order and cannot deadlock. Outcomes still follow
    # request order below.
    first_by_hash: dict[str, _Prepared] = {}
    for item in prepared:
        first_by_hash.setdefault(item.content_hash, item)
    stored_by_hash: dict[str, documents_repo.StoredDocument] = {}
    try:
        async with pool.connection() as conn, conn.transaction():
            for content_hash in sorted(first_by_hash):
                item = first_by_hash[content_hash]
                stored_by_hash[content_hash] = await documents_repo.insert_or_get(
                    conn,
                    collection_id=collection_id,
                    filename=item.filename,
                    content_hash=content_hash,
                    parsed=item.parsed,
                    language=item.language,
                )
            if meter is not None and receipt is not None and quick():  # last in the transaction
                duplicates = receipt.n - sum(d.created for d in stored_by_hash.values())
                if duplicates:
                    await meter.refund(conn, receipt, duplicates)
    except psycopg.errors.ForeignKeyViolation as exc:  # collection deleted since the check
        raise CollectionNotFound(f"Collection {collection_id} not found") from exc

    outcomes: list[IngestOutcome] = []
    seen: set[str] = set()
    for item in prepared:
        stored = stored_by_hash[item.content_hash]
        is_first = item.content_hash not in seen
        seen.add(item.content_hash)
        outcomes.append(
            IngestOutcome(
                id=stored.id,
                filename=stored.filename,
                content_hash=item.content_hash,
                parser_version=stored.parser_version,
                status="created" if is_first and stored.created else "duplicate",
            )
        )
    return outcomes
