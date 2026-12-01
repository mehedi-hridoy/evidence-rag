"""Collection: a named set of documents."""

from dataclasses import dataclass
from datetime import datetime

from evidencerag.domain.ids import CollectionId


@dataclass(frozen=True, slots=True, kw_only=True)
class Collection:
    id: CollectionId
    name: str
    created_at: datetime

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("name must not be blank")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
