"""Trace: what the engine did for one question (PRD §6, ADR-0028).

Stages: ``rewrite`` (ADR-015), ``vector``, ``bm25`` and ``fused`` (ADR-0035), ``reranked``
(RET-4), ``language_floor`` (ADR-0048), ``context``, and for chat ``generate`` and ``verify``.
An absent stage means it did not run.
Unknown optional keys inside a known stage are ignored on read (ADR-0028 §2).
"""

import math
from dataclasses import dataclass
from typing import Any, Literal, cast
from uuid import UUID

from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import ChunkId, IndexBuildId
from evidencerag.domain.verification import Verdict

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
class RankingStage:
    """A ranked list with its timing: the ``vector`` and ``fused`` stages."""

    hits: tuple[Hit, ...]
    ms: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "ms", float(self.ms))
        if not math.isfinite(self.ms) or self.ms < 0:
            raise ValueError("ms must be finite and >= 0")


VectorStage = RankingStage


@dataclass(frozen=True, slots=True, kw_only=True)
class Bm25Stage:
    hits: tuple[Hit, ...]
    ms: float
    tokenizer_version: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "ms", float(self.ms))
        if not math.isfinite(self.ms) or self.ms < 0:
            raise ValueError("ms must be finite and >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class RerankStage:
    """The cross-encoder step (RET-4): ``inputs`` is what it received, ``hits`` its output."""

    model: str
    inputs: tuple[Hit, ...]
    hits: tuple[Hit, ...]
    ms: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "ms", float(self.ms))
        if not math.isfinite(self.ms) or self.ms < 0:
            raise ValueError("ms must be finite and >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class LanguageFloorStage:
    """The final ranking under the language floor (ADR-0048). ``ms`` is the merge only."""

    hits: tuple[Hit, ...]
    languages: tuple[str | None, ...]  # languages[i] is the document label of hits[i]
    ms: float

    def __post_init__(self) -> None:
        if len(self.languages) != len(self.hits):
            raise ValueError("languages must have the same length as hits")
        object.__setattr__(self, "ms", float(self.ms))
        if not math.isfinite(self.ms) or self.ms < 0:
            raise ValueError("ms must be finite and >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextStage:
    chunks: tuple[ChunkId, ...]
    history_turns: int
    dropped_turns: int
    tokens: int
    dropped_message_ids: tuple[str, ...] = ()  # history turns cut by the token cap, oldest first

    def __post_init__(self) -> None:
        if min(self.history_turns, self.dropped_turns, self.tokens) < 0:
            raise ValueError("counts must be >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class RewriteStage:
    """The follow-up query rewrite (ADR-015). ``rewritten`` is the query retrieval used."""

    original: str
    rewritten: str
    latency_ms: float
    skipped: bool = False  # first turn: nothing to rewrite
    fallback: bool = False  # the rewrite failed or was unusable; ``rewritten == original``

    def __post_init__(self) -> None:
        _check_text("original", self.original)
        _check_text("rewritten", self.rewritten)
        object.__setattr__(self, "latency_ms", float(self.latency_ms))
        if not math.isfinite(self.latency_ms) or self.latency_ms < 0:
            raise ValueError("latency_ms must be finite and >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class GenerateStage:
    """The LLM step (ADR-0032 §7). ``finish_reason``: stop|length|no_context|cancelled|error."""

    model: str
    finish_reason: str
    output_chars: int
    first_token_ms: float | None
    total_ms: float
    seed: int | None = None  # sampling seed sent to the LLM; regenerates differ (CHAT-6)
    prompt_hash: str | None = None  # eval answer runs only (ADR-0040 §4)
    text: str | None = None  # eval answer runs only: the answer, so metrics can be recomputed

    def __post_init__(self) -> None:
        _check_text("text", self.text)
        if self.output_chars < 0:
            raise ValueError("output_chars must be >= 0")
        for name, value in (("first_token_ms", self.first_token_ms), ("total_ms", self.total_ms)):
            if value is not None:
                v = float(value)
                if not math.isfinite(v) or v < 0:
                    raise ValueError(f"{name} must be finite and >= 0")
                object.__setattr__(self, name, v)


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyStage:
    """Claim verification (ANS-4), on eval traces and, since ADR-0046, chat traces."""

    verifier: str
    ms: float
    claims: int
    model: str | None = None
    revision: str | None = None
    # Routing inputs (#145): language of the answer and the distinct languages of the context
    # chunks that have letters ("en" | "bn" | "other"). None on traces written before routing.
    language: str | None = None
    context_languages: tuple[str, ...] | None = None
    # Eval answer runs only (ADR-0040 §4); each is emitted only when set.
    thresholds: tuple[tuple[str, float], ...] | None = None  # nli/fake, sorted by name
    prompt_version: int | None = None  # llm
    error: str | None = None  # e.g. parse_error: then ``verdicts`` is None
    verdicts: tuple[Verdict, ...] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "ms", float(self.ms))
        if not math.isfinite(self.ms) or self.ms < 0:
            raise ValueError("ms must be finite and >= 0")


@dataclass(frozen=True, slots=True, kw_only=True)
class Trace:
    origin: Origin
    build_id: IndexBuildId
    config_hash: str
    query: str
    rewritten_query: str | None = None
    rewrite: RewriteStage | None = None
    vector: RankingStage | None = None
    bm25: Bm25Stage | None = None
    fused: RankingStage | None = None
    rerank: RerankStage | None = None
    language_floor: LanguageFloorStage | None = None
    context: ContextStage | None = None
    generate: GenerateStage | None = None
    verify: VerifyStage | None = None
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

    def ranked_hits(self) -> tuple[Hit, ...] | None:
        """The final ranking (ADR-0035): the last ranking stage that ran."""
        for stage in (self.rerank, self.fused, self.language_floor, self.vector, self.bm25):
            if stage is not None:
                return stage.hits
        return None

    def stages_to_json(self) -> dict[str, Any]:
        stages: dict[str, Any] = {}
        if self.rewrite is not None:
            stages["rewrite"] = {
                "original": self.rewrite.original,
                "rewritten": self.rewrite.rewritten,
                "latency_ms": self.rewrite.latency_ms,
                "skipped": self.rewrite.skipped,
                "fallback": self.rewrite.fallback,
            }
        if self.vector is not None:
            stages["vector"] = _ranking_json(self.vector)
        if self.bm25 is not None:
            stages["bm25"] = {
                **_ranking_json(self.bm25),
                "tokenizer_version": self.bm25.tokenizer_version,
            }
        if self.fused is not None:
            stages["fused"] = _ranking_json(self.fused)
        if self.rerank is not None:
            stages["reranked"] = {
                **_ranking_json(self.rerank),
                "model": self.rerank.model,
                "inputs": _hits_json(self.rerank.inputs),
            }
        if self.language_floor is not None:
            stages["language_floor"] = {
                **_ranking_json(self.language_floor),
                "languages": list(self.language_floor.languages),
            }
        if self.context is not None:
            stages["context"] = {
                "chunks": [str(c) for c in self.context.chunks],
                "history_turns": self.context.history_turns,
                "dropped_turns": self.context.dropped_turns,
                "tokens": self.context.tokens,
            }
            if self.context.dropped_message_ids:  # omitted when empty: older hashes stay valid
                stages["context"]["dropped_message_ids"] = list(self.context.dropped_message_ids)
        if self.generate is not None:
            stages["generate"] = {
                "model": self.generate.model,
                "finish_reason": self.generate.finish_reason,
                "output_chars": self.generate.output_chars,
                "first_token_ms": self.generate.first_token_ms,
                "total_ms": self.generate.total_ms,
            }
            if self.generate.seed is not None:  # omitted when unset: older hashes stay valid
                stages["generate"]["seed"] = self.generate.seed
            if self.generate.prompt_hash is not None:
                stages["generate"]["prompt_hash"] = self.generate.prompt_hash
            if self.generate.text is not None:
                stages["generate"]["text"] = self.generate.text
        if self.verify is not None:
            stages["verify"] = {
                "verifier": self.verify.verifier,
                "ms": self.verify.ms,
                "claims": self.verify.claims,
                "model": self.verify.model,
                "revision": self.verify.revision,
            }
            if self.verify.language is not None:  # omitted when unset: older hashes stay valid
                stages["verify"]["language"] = self.verify.language
                stages["verify"]["context_languages"] = list(self.verify.context_languages or ())
            v = stages["verify"]
            if self.verify.thresholds is not None:
                v["thresholds"] = dict(self.verify.thresholds)
            if self.verify.prompt_version is not None:
                v["prompt_version"] = self.verify.prompt_version
            if self.verify.error is not None:
                v["error"] = self.verify.error
            if self.verify.verdicts is not None:
                v["verdicts"] = [
                    {
                        "sentence_idx": x.sentence_idx,
                        "verdict": x.verdict,
                        "chunk_id": None if x.chunk_id is None else str(x.chunk_id),
                        # score is for nli/fake only; the llm verifier has none (ADR-0040 §4)
                        **({} if self.verify.verifier == "llm" else {"score": x.score}),
                        "start": x.start,
                        "end": x.end,
                    }
                    for x in self.verify.verdicts
                ]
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
        vector = _ranking_from_json(stages["vector"]) if "vector" in stages else None
        fused = _ranking_from_json(stages["fused"]) if "fused" in stages else None
        bm25 = None
        if "bm25" in stages:
            b = _ranking_from_json(stages["bm25"])
            bm25 = Bm25Stage(
                hits=b.hits, ms=b.ms, tokenizer_version=int(stages["bm25"]["tokenizer_version"])
            )
        rerank = None
        if "reranked" in stages:
            r = stages["reranked"]
            rerank = RerankStage(
                model=r["model"],
                inputs=_hits_from_json(r["inputs"]),
                hits=_hits_from_json(r["hits"]),
                ms=float(r["ms"]),
            )
        language_floor = None
        if "language_floor" in stages:
            f = stages["language_floor"]
            language_floor = LanguageFloorStage(
                hits=_hits_from_json(f["hits"]),
                languages=tuple(f["languages"]),
                ms=float(f["ms"]),
            )
        context = None
        if "context" in stages:
            c = stages["context"]
            context = ContextStage(
                chunks=tuple(ChunkId(UUID(x)) for x in c["chunks"]),
                history_turns=c["history_turns"],
                dropped_turns=c["dropped_turns"],
                tokens=c["tokens"],
                dropped_message_ids=tuple(c.get("dropped_message_ids", ())),
            )
        rewrite = None
        if "rewrite" in stages:
            r = stages["rewrite"]
            rewrite = RewriteStage(
                original=r["original"],
                rewritten=r["rewritten"],
                latency_ms=float(r["latency_ms"]),
                skipped=bool(r["skipped"]),
                fallback=bool(r["fallback"]),
            )
        generate = None
        if "generate" in stages:
            g = stages["generate"]
            first = g.get("first_token_ms")
            generate = GenerateStage(
                model=g["model"],
                finish_reason=g["finish_reason"],
                output_chars=g["output_chars"],
                first_token_ms=None if first is None else float(first),
                total_ms=float(g["total_ms"]),
                seed=g.get("seed"),
                prompt_hash=g.get("prompt_hash"),
                text=g.get("text"),
            )
        verify = None
        if "verify" in stages:
            v = stages["verify"]
            verify = VerifyStage(
                verifier=v["verifier"],
                ms=float(v["ms"]),
                claims=int(v["claims"]),
                model=v.get("model"),
                revision=v.get("revision"),
                language=v.get("language"),
                context_languages=(
                    None if v.get("context_languages") is None else tuple(v["context_languages"])
                ),
                thresholds=(
                    None
                    if "thresholds" not in v
                    else tuple(sorted((k, float(x)) for k, x in v["thresholds"].items()))
                ),
                prompt_version=v.get("prompt_version"),
                error=v.get("error"),
                verdicts=(
                    None
                    if "verdicts" not in v
                    else tuple(
                        Verdict(
                            sentence_idx=x["sentence_idx"],
                            verdict=x["verdict"],
                            chunk_id=None
                            if x["chunk_id"] is None
                            else ChunkId(UUID(x["chunk_id"])),
                            score=float(x.get("score", 0.0)),
                            start=x["start"],
                            end=x["end"],
                        )
                        for x in v["verdicts"]
                    )
                ),
            )
        return cls(
            origin=cast(Origin, origin),
            build_id=build_id,
            config_hash=config_hash,
            query=query,
            rewritten_query=rewritten_query,
            rewrite=rewrite,
            vector=vector,
            bm25=bm25,
            fused=fused,
            rerank=rerank,
            language_floor=language_floor,
            context=context,
            generate=generate,
            verify=verify,
            schema_version=schema_version,
        )


def _hits_json(hits: tuple[Hit, ...]) -> list[dict[str, Any]]:
    return [{"chunk": str(h.chunk), "rank": h.rank, "score": h.score} for h in hits]


def _hits_from_json(items: list[dict[str, Any]]) -> tuple[Hit, ...]:
    return tuple(
        Hit(chunk=ChunkId(UUID(h["chunk"])), rank=h["rank"], score=float(h["score"])) for h in items
    )


def _ranking_json(
    stage: RankingStage | Bm25Stage | RerankStage | LanguageFloorStage,
) -> dict[str, Any]:
    return {"hits": _hits_json(stage.hits), "ms": stage.ms}


def _ranking_from_json(v: dict[str, Any]) -> RankingStage:
    return RankingStage(hits=_hits_from_json(v["hits"]), ms=float(v["ms"]))


def _is_volatile(key: str) -> bool:
    return key in ("ms", "llm_call") or key.endswith("_ms") or key.endswith("_at")


def deterministic_view(value: Any) -> Any:
    """Drop timing keys (``ms``, ``*_ms``, ``*_at``) and ``llm_call`` references, recursively."""
    if isinstance(value, dict):
        return {k: deterministic_view(v) for k, v in value.items() if not _is_volatile(k)}
    if isinstance(value, list):
        return [deterministic_view(v) for v in value]
    return value
