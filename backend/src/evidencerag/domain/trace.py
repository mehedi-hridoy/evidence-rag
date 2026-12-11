"""Trace: what the engine did for one question (PRD §6, ADR-0028).

Phase 2 records the ``vector`` and ``context`` stages. An absent stage means it did not run.
Unknown optional keys inside a known stage are ignored on read (ADR-0028 §2).
"""

import math
from dataclasses import dataclass
from typing import Any, Literal, cast
from uuid import UUID

from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import ChunkId, IndexBuildId

TRACE_SCHEMA_VERSION = 1

Origin = Literal["chat", "eval"]
_ORIGINS = ("chat", "eval")


class UnknownTraceVersionError(ValueError):
    pass


def _check_text(name: str, value: str | None) -> None:
    """Postgres TEXT cannot hold NUL, and a lone surrogate cannot be encoded as UTF-8."""
    if value is None:
        return
    if "\x00" in value:
        raise ValueError(f"{name} must not contain NUL")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{name} must not contain lone surrogates") from None


@dataclass(frozen=True, slots=True, kw_only=True)
class Hit:
    chunk: ChunkId
    rank: int
    score: float

    def __post_init__(self) -> None:
        if self.rank < 1:
            raise ValueError("rank must be >= 1")
        object.__setattr__(self, "score", float(self.score))
        if not math.isfinite(self.score):
            raise ValueError("score must be finite")


@dataclass(frozen=True, slots=True, kw_only=True)
class VectorStage:
    hits: tuple[Hit, ...]
    ms: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "ms", float(self.ms))
        if not math.isfinite(self.ms) or self.ms < 0:
            raise ValueError("ms must be finite and >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextStage:
    chunks: tuple[ChunkId, ...]
    history_turns: int
    dropped_turns: int
    tokens: int

    def __post_init__(self) -> None:
        if min(self.history_turns, self.dropped_turns, self.tokens) < 0:
            raise ValueError("counts must be >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class Trace:
    origin: Origin
    build_id: IndexBuildId
    config_hash: str
    query: str
    rewritten_query: str | None = None
    vector: VectorStage | None = None
    context: ContextStage | None = None
    schema_version: int = TRACE_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.origin not in _ORIGINS:
            raise ValueError(f"origin must be one of {_ORIGINS}")
        if not self.config_hash:
            raise ValueError("config_hash must not be empty")
        _check_text("query", self.query)
        _check_text("rewritten_query", self.rewritten_query)
        if self.schema_version != TRACE_SCHEMA_VERSION:
            raise UnknownTraceVersionError(f"unknown trace schema_version {self.schema_version}")

    def stages_to_json(self) -> dict[str, Any]:
        stages: dict[str, Any] = {}
        if self.vector is not None:
            stages["vector"] = {
                "hits": [
                    {"chunk": str(h.chunk), "rank": h.rank, "score": h.score}
                    for h in self.vector.hits
                ],
                "ms": self.vector.ms,
            }
        if self.context is not None:
            stages["context"] = {
                "chunks": [str(c) for c in self.context.chunks],
                "history_turns": self.context.history_turns,
                "dropped_turns": self.context.dropped_turns,
                "tokens": self.context.tokens,
            }
        return stages

    def to_json(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "origin": self.origin,
            "build_id": str(self.build_id),
            "config_hash": self.config_hash,
            "query": self.query,
            "rewritten_query": self.rewritten_query,
            "stages": self.stages_to_json(),
        }

    def to_canonical_bytes(self) -> bytes:
        return canonical_json(self.to_json())

    def det_hash(self) -> str:
        """Hash of the trace without timings (ADR-0028 §4); equal for equal retrieval.

        Compute once from the in-memory trace at write time and store it. Never recompute it
        from a loaded trace: JSONB does not preserve every float spelling (e.g. 1e+20 -> int).
        """
        doc = self.to_json()
        doc["stages"] = deterministic_view(doc["stages"])
        return sha256_hex(canonical_json(doc))

    @classmethod
    def from_json(cls, doc: dict[str, Any]) -> "Trace":
        return cls.from_columns(
            origin=doc["origin"],
            build_id=IndexBuildId(UUID(doc["build_id"])),
            config_hash=doc["config_hash"],
            query=doc["query"],
            rewritten_query=doc.get("rewritten_query"),
            stages=doc.get("stages", {}),
            schema_version=doc["schema_version"],
        )

    @classmethod
    def from_columns(
        cls,
        *,
        origin: str,
        build_id: IndexBuildId,
        config_hash: str,
        query: str,
        rewritten_query: str | None,
        stages: dict[str, Any],
        schema_version: int,
    ) -> "Trace":
        """Rebuild from DB columns. Unknown schema versions fail loudly (ADR-0028 §2)."""
        if schema_version != TRACE_SCHEMA_VERSION:
            raise UnknownTraceVersionError(f"unknown trace schema_version {schema_version}")
        vector = None
        if "vector" in stages:
            v = stages["vector"]
            vector = VectorStage(
                hits=tuple(
                    Hit(chunk=ChunkId(UUID(h["chunk"])), rank=h["rank"], score=float(h["score"]))
                    for h in v["hits"]
                ),
                ms=float(v["ms"]),
            )
        context = None
        if "context" in stages:
            c = stages["context"]
            context = ContextStage(
                chunks=tuple(ChunkId(UUID(x)) for x in c["chunks"]),
                history_turns=c["history_turns"],
                dropped_turns=c["dropped_turns"],
                tokens=c["tokens"],
            )
        return cls(
            origin=cast(Origin, origin),
            build_id=build_id,
            config_hash=config_hash,
            query=query,
            rewritten_query=rewritten_query,
            vector=vector,
            context=context,
            schema_version=schema_version,
        )


def _is_volatile(key: str) -> bool:
    return key in ("ms", "llm_call") or key.endswith("_ms") or key.endswith("_at")


def deterministic_view(value: Any) -> Any:
    """Drop timing keys (``ms``, ``*_ms``, ``*_at``) and ``llm_call`` references, recursively."""
    if isinstance(value, dict):
        return {k: deterministic_view(v) for k, v in value.items() if not _is_volatile(k)}
    if isinstance(value, list):
        return [deterministic_view(v) for v in value]
    return value
