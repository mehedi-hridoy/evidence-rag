from functools import partial
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Query, Request, Response, UploadFile

from evidencerag.domain.collection import Collection
from evidencerag.interfaces.api.cursor import InvalidCursor, decode_cursor, encode_cursor
from evidencerag.interfaces.api.demo import meter
from evidencerag.interfaces.api.errors import PayloadTooLarge, ValidationFailed
from evidencerag.interfaces.api.schemas import (
    CollectionListOut,
    CollectionOut,
    CollectionSummaryOut,
    CreateCollectionRequest,
    DocumentListOut,
    DocumentOut,
    RenameCollectionRequest,
    UploadedDocumentOut,
    UploadOut,
    has_control_chars,
    sanitize_filename,
)
from evidencerag.services import collections as collections_service
from evidencerag.services import conversations as conversations_service
from evidencerag.services import documents as documents_service
from evidencerag.services.errors import TooLongForDemo
from evidencerag.services.ingest import UPLOAD_DEADLINE_S, IncomingFile, ingest_documents
from evidencerag.services.parse_queue import lane_for
from evidencerag.settings import Settings

router = APIRouter()

MAX_FILENAME_CHARS = 255


def _out(collection: Collection) -> CollectionOut:
    return CollectionOut(id=collection.id, name=collection.name, created_at=collection.created_at)


@router.post("/collections", status_code=201)
async def create_collection(body: CreateCollectionRequest, request: Request) -> CollectionOut:
    collection = await collections_service.create_collection(
        request.app.state.pool, body.name, visitor=request.state.visitor, meter=meter(request)
    )
    return _out(collection)


@router.get("/collections")
async def list_collections(
    request: Request,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> CollectionListOut:
    try:
        after = decode_cursor(cursor) if cursor is not None else None
    except InvalidCursor as exc:
        raise ValidationFailed("Invalid request: query.cursor (invalid_cursor)") from exc
    page = await collections_service.list_collections(
        request.app.state.pool, visitor=request.state.visitor, after=after, limit=limit
    )
    return CollectionListOut(
        items=[
            CollectionSummaryOut(
                id=c.id,
                name=c.name,
                created_at=c.created_at,
                document_count=c.document_count,
                active_build_id=c.active_build_id,
                test_data=c.test_data,
                sample=c.sample and request.state.visitor is not None,
            )
            for c in page.items
        ],
        next_cursor=encode_cursor(page.next_after) if page.next_after is not None else None,
    )


@router.patch("/collections/{collection_id}")
async def rename_collection(
    collection_id: UUID, body: RenameCollectionRequest, request: Request
) -> CollectionOut:
    collection = await collections_service.rename_collection(
        request.app.state.pool, collection_id, body.name
    )
    return _out(collection)


@router.delete("/collections/{collection_id}", status_code=204)
async def delete_collection(
    collection_id: UUID, request: Request, with_contents: bool = False
) -> Response:
    """Without ``with_contents`` only an empty collection is deleted (409 otherwise). With it the
    collection, its documents and its chats are removed from the app (ADR-0056)."""
    state = request.app.state
    if with_contents:
        await conversations_service.remove_collection(state.pool, state.registry, collection_id)
    else:
        await collections_service.delete_collection(state.pool, collection_id)
    return Response(status_code=204)


@router.delete("/collections/{collection_id}/documents/{document_id}", status_code=204)
async def delete_document(collection_id: UUID, document_id: UUID, request: Request) -> Response:
    await documents_service.delete_document(request.app.state.pool, collection_id, document_id)
    return Response(status_code=204)


@router.get("/collections/{collection_id}/documents")
async def list_documents(collection_id: UUID, request: Request) -> DocumentListOut:
    docs = await documents_service.list_documents(request.app.state.pool, collection_id)
    return DocumentListOut(
        items=[
            DocumentOut(
                id=d.id,
                filename=d.filename,
                content_hash=d.content_hash,
                created_at=d.created_at,
                char_count=d.char_count,
                language=d.language,
            )
            for d in docs
        ]
    )


@router.post("/collections/{collection_id}/documents")
async def upload_documents(
    collection_id: UUID,
    request: Request,
    files: Annotated[list[UploadFile], File()],
) -> UploadOut:
    settings = request.app.state.settings
    if settings.demo and len(files) > 1:
        raise TooLongForDemo("The demo takes one file at a time.")
    if len(files) > settings.max_files_per_request:
        raise PayloadTooLarge(f"At most {settings.max_files_per_request} files per request")
    queue = request.app.state.parse_queue
    # Refuse before the files are read into memory.
    lanes = {lane for f in files if (lane := lane_for(f.filename or "", f.size or 0))}
    with queue.admit(lanes):
        incoming = await _read(files, settings)
        outcomes = await ingest_documents(
            request.app.state.pool,
            request.app.state.parsers,
            collection_id,
            incoming,
            queue=queue,
            abandoned=partial(_disconnected, request),
            deadline_s=UPLOAD_DEADLINE_S,
            memory_bytes=settings.parse_memory_mb * 1024 * 1024,
            parse_timeout_s=settings.demo_parse_timeout_s if settings.demo else None,
            cap=request.app.state.passage_cap,
            meter=meter(request),
        )
    return UploadOut(
        documents=[
            UploadedDocumentOut(
                id=o.id,
                filename=o.filename,
                content_hash=o.content_hash,
                parser_version=o.parser_version,
                status=o.status,
            )
            for o in outcomes
        ]
    )


async def _disconnected(request: Request) -> None:
    """Return once the client has gone. The body is already consumed, so this only waits."""
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _read(files: list[UploadFile], settings: Settings) -> list[IncomingFile]:
    incoming: list[IncomingFile] = []
    for file in files:
        if not file.filename:
            raise ValidationFailed("Invalid request: files (missing_filename)")
        if len(file.filename) > MAX_FILENAME_CHARS or has_control_chars(file.filename):
            raise ValidationFailed("Invalid request: files (invalid_filename)")
        filename = sanitize_filename(file.filename)
        if not filename:
            raise ValidationFailed("Invalid request: files (invalid_filename)")
        if file.size is not None and file.size > settings.max_file_bytes:
            raise PayloadTooLarge(f"{filename!r} exceeds the per-file size limit")
        if settings.demo and (file.size is None or file.size > settings.demo_max_file_bytes):
            megabytes = settings.demo_max_file_bytes / 1024 / 1024
            raise TooLongForDemo(f"The demo takes files of at most {megabytes:g} MB.")
        data = await file.read()
        if len(data) > settings.max_file_bytes:
            raise PayloadTooLarge(f"{filename!r} exceeds the per-file size limit")
        incoming.append(IncomingFile(filename=filename, data=data))
    return incoming
