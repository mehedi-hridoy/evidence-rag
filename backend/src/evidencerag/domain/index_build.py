"""IndexBuild: an immutable, identified set of chunks and vectors (ADR-0027)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from evidencerag.domain.ids import CollectionId, IndexBuildId


class BuildStatus(StrEnum):
    BUILDING = "building"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexBuild:
    id: IndexBuildId
    collection_id: CollectionId
    doc_set_hash: str
    config_hash: str
    chunker_config: dict[str, Any]
    embed_model: str
    embed_revision: str
    status: BuildStatus
    environment: dict[str, Any]
    created_at: datetime
    finished_at: datetime | None
    created: bool = True  # False: start() returned an already existing build
