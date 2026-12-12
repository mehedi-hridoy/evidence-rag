import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints


def has_control_chars(value: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in value)


def no_control_chars(value: str) -> str:
    if has_control_chars(value):
        raise ValueError("must not contain control characters")
    return value


CollectionName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(no_control_chars),
]


class CreateCollectionRequest(BaseModel):
    name: CollectionName


class RenameCollectionRequest(BaseModel):
    name: CollectionName


class CollectionOut(BaseModel):
    id: UUID
    name: str
    created_at: datetime


class CollectionSummaryOut(CollectionOut):
    document_count: int
    active_build_id: UUID | None


class CollectionListOut(BaseModel):
    items: list[CollectionSummaryOut]
    next_cursor: str | None


class UploadedDocumentOut(BaseModel):
    id: UUID
    filename: str = Field(
        description="Filename as stored; for a duplicate this is the stored document's filename."
    )
    content_hash: str
    parser_version: str
    status: Literal["created", "duplicate"]


class UploadOut(BaseModel):
    documents: list[UploadedDocumentOut]


class StartIndexBuildRequest(BaseModel):
    """Fixed-size chunker settings; omitted fields default from settings."""

    chunk_tokens: int | None = Field(default=None, ge=1, le=500)
    overlap_tokens: int | None = Field(default=None, ge=0)


class IndexBuildOut(BaseModel):
    id: UUID
    collection_id: UUID
    status: Literal["building", "ready", "failed"]
    chunker_config: dict[str, object]
    embed_model: str
    embed_revision: str
    active: bool = Field(description="True when this is the collection's active build.")
    created_at: datetime
    finished_at: datetime | None


class IndexBuildListOut(BaseModel):
    items: list[IndexBuildOut]


class DocumentOut(BaseModel):
    id: UUID
    filename: str
    content_hash: str
    created_at: datetime
    char_count: int


class DocumentListOut(BaseModel):
    items: list[DocumentOut]
