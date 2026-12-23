"""Upload ingestion: parse and hash off the event loop, then store the batch atomically.

PDFs are parsed in a worker process. pdfminer is pure Python, so in a thread it holds the GIL and
every other request, including answer streams, slows down by two orders of magnitude.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal
from uuid import UUID

import anyio.to_process
import anyio.to_thread
import psycopg.errors
from anyio.lowlevel import RunVar

from evidencerag.adapters.parsers.limits import parse_within
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.language import Language, text_language
from evidencerag.domain.document import LegacyBangla, ParsedDocument, Parser, ParseRejected
from evidencerag.services.errors import (
    CollectionNotFound,
    LegacyBanglaEncoding,
    ParseFailed,
    UnsupportedMediaType,
)

# A full 500-page PDF reads in about 50 s on the development machine.
PARSE_TIMEOUT_S = 180.0
PARSE_MEMORY_BYTES = 1024 * 1024 * 1024
# One PDF at a time, so that concurrent uploads do not multiply the parsing memory.
_PARSE_SLOT: RunVar[anyio.CapacityLimiter] = RunVar("parse_slot")


def _parse_slot() -> anyio.CapacityLimiter:
    """One limiter per event loop."""
    try:
        return _PARSE_SLOT.get()
    except LookupError:
        limiter = anyio.CapacityLimiter(1)
        _PARSE_SLOT.set(limiter)
        return limiter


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


def _suffix(filename: str) -> str:
    return PurePosixPath(filename).suffix.lower()


async def _parse(filename: str, data: bytes, parser: Parser) -> ParsedDocument:
    """Run one parser off the event loop and map its failures to service errors."""
    try:
        if _suffix(filename) != ".pdf":
            return await anyio.to_thread.run_sync(parser, data)
        async with _parse_slot():
            # Cancelling kills the worker, so a pathological file cannot keep the slot.
            with anyio.fail_after(PARSE_TIMEOUT_S):
                return await anyio.to_process.run_sync(
                    parse_within, parser, data, PARSE_MEMORY_BYTES, cancellable=True
                )
    except LegacyBangla as exc:
        raise LegacyBanglaEncoding(f"Could not parse {filename!r}: {exc}") from exc
    except ParseRejected as exc:
        raise ParseFailed(f"Could not parse {filename!r}: {exc}") from exc
    except ValueError as exc:  # parser contract: bad input raises ValueError
        raise ParseFailed(f"Could not parse {filename!r}") from exc
    except TimeoutError as exc:
        raise ParseFailed(
            f"Could not parse {filename!r}: reading it took more than "
            f"{PARSE_TIMEOUT_S:.0f} seconds; split it into smaller files"
        ) from exc
    except anyio.BrokenWorkerProcess as exc:  # the worker crashed or was killed
        raise ParseFailed(f"Could not parse {filename!r}") from exc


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
) -> list[IngestOutcome]:
    """Store `files` in one transaction; outcomes are in request order (ADR-0025)."""
    async with pool.connection() as conn:
        if not await collections_repo.exists(conn, collection_id):
            raise CollectionNotFound(f"Collection {collection_id} not found")

    for file in files:
        if _suffix(file.filename) not in parsers:
            raise UnsupportedMediaType(f"Unsupported file type: {file.filename!r}")

    prepared: list[_Prepared] = []
    for file in files:
        parsed = await _parse(file.filename, file.data, parsers[_suffix(file.filename)])
        prepared.append(await anyio.to_thread.run_sync(_describe, file, parsed))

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
