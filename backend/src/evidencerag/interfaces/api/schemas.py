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


class CollectionListOut(BaseModel):
    items: list[CollectionOut]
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
