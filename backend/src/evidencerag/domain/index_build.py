"""IndexBuild: an immutable, identified set of chunks and vectors (ADR-0027)."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import CollectionId, DocumentId, IndexBuildId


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
    # Why it failed, in words meant for the person (a daily limit); None for other failures.
    error_message: str | None = None


class Tokenizer(Protocol):
    """Token character spans of a text (ADR-0026 §4)."""

    def token_spans(self, text: str) -> list[tuple[int, int]]: ...


class ChunkFn(Protocol):
    """A configured chunker. Must satisfy ``chunk.text == text[chunk.start:chunk.end]``."""

    def __call__(
        self,
        *,
        document_id: DocumentId,
        text: str,
        sections: Sequence[Section],
        tokens: Sequence[tuple[int, int]],
    ) -> list[Chunk]: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class ChunkerSpec:
    """A chunker's identity (name, VERSION, params) plus the callable that runs it."""

    name: str
    version: str
    params: Mapping[str, int | str | bool]
    fn: ChunkFn

    def config(self) -> dict[str, Any]:
        return {**self.params, "name": self.name, "version": self.version}


@dataclass(frozen=True, slots=True, kw_only=True)
class EmbedderIdentity:
    model: str
    revision: str
    query_prefix: str
    passage_prefix: str
    max_seq_length: int
    dim: int


def doc_set_hash(docs: Iterable[tuple[str, str]]) -> str:
    """Hash of sorted (content_hash, parser_version) pairs (ADR-0027 §2)."""
    pairs = sorted([content_hash, parser_version] for content_hash, parser_version in docs)
    return sha256_hex(canonical_json({"kind": "doc-set", "v": 1, "documents": pairs}))


def config_hash(chunker: ChunkerSpec, embedder: EmbedderIdentity) -> str:
    """Hash of chunker and embedder identity (ADR-0027 §3)."""
    body = {
        "kind": "index-build-config",
        "v": 1,
        "chunker": chunker.config(),
        "embedder": {
            "model": embedder.model,
            "revision": embedder.revision,
            "query_prefix": embedder.query_prefix,
            "passage_prefix": embedder.passage_prefix,
            "max_seq_length": embedder.max_seq_length,
            "dim": embedder.dim,
        },
    }
    return sha256_hex(canonical_json(body))
