"""The shared pipeline-config contract (ADR-0033).

``normalize_pipeline_config`` is the one strict parser (chat, runs, YAML). Its output is what is
stored in ``pipeline_configs`` and hashed. ``ChatConfig`` is the typed view chat uses.
"""

import math
from dataclasses import dataclass
from typing import Any, Literal, cast

from evidencerag.domain.canonical import pipeline_config_hash

DEFAULTS: dict[str, Any] = {
    "retrieval_k": 20,
    "budget_tokens": 2000,
    "history_max_turns": 6,
    "history_max_tokens": 1000,
    "max_output_tokens": 600,
    "temperature": 0.0,
}
_INT_KEYS = (
    "retrieval_k",
    "budget_tokens",
    "history_max_turns",
    "history_max_tokens",
    "max_output_tokens",
)
RETRIEVERS = ("vector", "bm25", "hybrid")
Retriever = Literal["vector", "bm25", "hybrid"]
Stopwords = Literal["none", "english"]
# Keys that apply to only some retrievers (ADR-0035): filled in there, rejected elsewhere.
_RETRIEVER_DEFAULTS: dict[str, dict[str, Any]] = {
    "vector": {},
    "bm25": {"bm25_k1": 1.2, "bm25_b": 0.75, "bm25_stopwords": "none"},
    "hybrid": {
        "bm25_k1": 1.2,
        "bm25_b": 0.75,
        "bm25_stopwords": "none",
        "vector_k": 50,
        "bm25_k": 50,
        "rrf_k": 60,
    },
}
_RETRIEVER_KEYS = frozenset(k for d in _RETRIEVER_DEFAULTS.values() for k in d)
# ADR-0038: pinned, not configurable. Domain may import only stdlib, so this id is repeated in
# evidencerag.model_pins; a unit test (test_model_cache) asserts they stay equal.
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
_RERANK_DEFAULTS: dict[str, Any] = {"enabled": False, "top_n": 20}
# ADR-0048: optional, vector only, and not in DEFAULTS so existing hashes keep their meaning.
_LANGUAGE_FLOOR_DEFAULTS: dict[str, Any] = {"enabled": False, "every": 4}
_KEYS = frozenset(
    {
        *DEFAULTS,
        "model",
        "retriever",
        "rewrite",
        "rerank",
        "verify",
        "language_floor",
        *_RETRIEVER_KEYS,
    }
)
# ADR-0040 §2: the optional ``verify`` block. Per kind: the keys it takes (``model`` is the LLM's
# id; nli/mnli models are pinned) and whether thresholds apply (llm decides by prompt, not score).
_VERIFY_KINDS = ("nli", "llm", "fake")
_MULTILINGUAL_KINDS = ("mnli", "llm", "fake")
_THRESHOLD_KEYS = ("supported_threshold", "misattributed_threshold")
_DEFAULT_THRESHOLD = 0.5


def normalize_pipeline_config(body: dict[str, Any]) -> dict[str, Any]:
    """The one strict parser for pipeline configs (chat and runs; flat keys).

    Returns the normalized body: every default filled in, ``temperature`` a float, ``model``
    present only when given. An unknown key or a wrong type raises ValueError. This is the form
    that gets stored and hashed, so ``{}`` and the same config with defaults written out are the
    same config.
    """
    unknown = sorted(set(body) - _KEYS)
    if unknown:
        raise ValueError(f"unknown config keys: {', '.join(unknown)}")
    retriever = body.get("retriever", "vector")
    if not isinstance(retriever, str) or retriever not in RETRIEVERS:
        raise ValueError(f"retriever must be one of {', '.join(RETRIEVERS)}")
    applicable = _RETRIEVER_DEFAULTS[retriever]
    for key in sorted(set(body) & _RETRIEVER_KEYS):
        if key not in applicable:
            raise ValueError(f"{key} does not apply to retriever '{retriever}'")
    if "language_floor" in body and retriever != "vector":
        raise ValueError(f"language_floor does not apply to retriever '{retriever}'")
    merged = {**DEFAULTS, **applicable, "retriever": retriever, **body}
    for key in (*_INT_KEYS, *(k for k in ("vector_k", "bm25_k", "rrf_k") if k in merged)):
        value = merged[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{key} must be an integer >= 1")
    temp = merged["temperature"]
    if isinstance(temp, bool) or not isinstance(temp, int | float) or not 0 <= temp <= 2:
        raise ValueError("temperature must be a number between 0 and 2")
    merged["temperature"] = float(temp)
    if "rewrite" in merged:  # optional block (ADR-0039): absent means no rewrite
        merged["rewrite"] = _normalize_rewrite(merged["rewrite"])
    if "bm25_k1" in merged:
        for key in ("bm25_k1", "bm25_b"):
            v = merged[key]
            if isinstance(v, bool) or not isinstance(v, int | float) or not _finite(v):
                raise ValueError(f"{key} must be a number")
            merged[key] = float(v)
        if merged["bm25_k1"] <= 0:
            raise ValueError("bm25_k1 must be > 0")
        if not 0 <= merged["bm25_b"] <= 1:
            raise ValueError("bm25_b must be between 0 and 1")
        if merged["bm25_stopwords"] not in ("none", "english"):
            raise ValueError("bm25_stopwords must be 'none' or 'english'")
    if "rerank" in merged:
        merged["rerank"] = _normalize_rerank(merged["rerank"])
    if "language_floor" in merged:
        merged["language_floor"] = _normalize_language_floor(merged["language_floor"])
        if merged["language_floor"]["enabled"] and merged.get("rerank", {}).get("enabled"):
            raise ValueError("language_floor cannot be combined with an enabled rerank")
    if "verify" in merged:
        merged["verify"] = _normalize_verify(merged["verify"])
    if "model" in merged and (not isinstance(merged["model"], str) or not merged["model"].strip()):
        raise ValueError("model must be a non-empty string")
    return merged


def _normalize_rewrite(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("rewrite must be an object")
    unknown = sorted(set(value) - {"enabled"})
    if unknown:
        raise ValueError(f"unknown rewrite keys: {', '.join(map(str, unknown))}")
    enabled = value.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("rewrite.enabled must be a boolean")
    return {"enabled": enabled}


def _normalize_rerank(value: Any) -> dict[str, Any]:
    """``rerank`` is optional (absent keeps old config hashes); when given, defaults are filled."""
    if not isinstance(value, dict):
        raise ValueError("rerank must be an object")
    unknown = sorted(set(value) - set(_RERANK_DEFAULTS))
    if unknown:
        raise ValueError(f"unknown rerank keys: {', '.join(unknown)}")
    out = {**_RERANK_DEFAULTS, **value}
    if not isinstance(out["enabled"], bool):
        raise ValueError("rerank.enabled must be a boolean")
    top_n = out["top_n"]
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
        raise ValueError("rerank.top_n must be an integer >= 1")
    return out


def _normalize_language_floor(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("language_floor must be an object")
    unknown = sorted(set(value) - set(_LANGUAGE_FLOOR_DEFAULTS))
    if unknown:
        raise ValueError(f"unknown language_floor keys: {', '.join(map(str, unknown))}")
    out = {**_LANGUAGE_FLOOR_DEFAULTS, **value}
    if not isinstance(out["enabled"], bool):
        raise ValueError("language_floor.enabled must be a boolean")
    every = out["every"]
    if isinstance(every, bool) or not isinstance(every, int) or every < 2:
        raise ValueError("language_floor.every must be an integer >= 2")
    return out


def _normalize_verify(value: Any) -> dict[str, Any]:
    """``verify`` is optional (absent keeps old config hashes and means no verification)."""
    if not isinstance(value, dict):
        raise ValueError("verify must be an object")
    out = _normalize_verifier_spec(
        value, "verify", _VERIFY_KINDS, extra=frozenset({"multilingual"})
    )
    if "multilingual" in value:
        sub = value["multilingual"]
        if not isinstance(sub, dict):
            raise ValueError("verify.multilingual must be an object")
        out["multilingual"] = _normalize_verifier_spec(
            sub, "verify.multilingual", _MULTILINGUAL_KINDS
        )
    return out


def _normalize_verifier_spec(
    value: dict[str, Any],
    where: str,
    kinds: tuple[str, ...],
    extra: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    unknown = sorted(set(value) - {"kind", "model", *_THRESHOLD_KEYS, *extra})
    if unknown:
        raise ValueError(f"unknown {where} keys: {', '.join(map(str, unknown))}")
    kind = value.get("kind")
    if not isinstance(kind, str) or kind not in kinds:
        raise ValueError(f"{where}.kind must be one of {', '.join(kinds)}")
    out: dict[str, Any] = {"kind": kind}
    if kind == "llm":
        model = value.get("model")
        if not isinstance(model, str) or not model.strip():
            raise ValueError(f"{where}.model is required for kind 'llm'")
        out["model"] = model
        for key in _THRESHOLD_KEYS:
            if key in value:
                raise ValueError(f"{where}.{key} does not apply to kind 'llm'")
        return out
    if "model" in value:
        raise ValueError(f"{where}.model does not apply to kind '{kind}' (the model is pinned)")
    for key in _THRESHOLD_KEYS:
        t = value.get(key, _DEFAULT_THRESHOLD)
        if isinstance(t, bool) or not isinstance(t, int | float) or not _finite(t):
            raise ValueError(f"{where}.{key} must be a number")
        if not 0 <= t <= 1:
            raise ValueError(f"{where}.{key} must be between 0 and 1")
        out[key] = float(t)
    return out


def _finite(v: int | float) -> bool:
    try:
        return math.isfinite(v)
    except OverflowError:
        return False


def normalized_config_hash(body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """``(normalized body, pipeline_config_hash(normalized body))`` (ADR-0028 §1)."""
    normalized = normalize_pipeline_config(body)
    return normalized, pipeline_config_hash(normalized)


@dataclass(frozen=True, slots=True, kw_only=True)
class RerankConfig:
    enabled: bool
    top_n: int


@dataclass(frozen=True, slots=True, kw_only=True)
class LanguageFloorConfig:
    """The normalized ``language_floor`` block (ADR-0048)."""

    enabled: bool
    every: int


@dataclass(frozen=True, slots=True, kw_only=True)
class MultilingualVerifyConfig:
    """The ``verify.multilingual`` sub-block: used when any Bangla is in the answer or context."""

    kind: Literal["mnli", "llm", "fake"]
    model: str | None = None  # llm only
    supported_threshold: float | None = None  # mnli/fake only
    misattributed_threshold: float | None = None


def _present(**fields: Any) -> dict[str, Any]:
    return {k: v for k, v in fields.items() if v is not None}


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyConfig:
    """The normalized ``verify`` block (ADR-0040 §2); inapplicable keys are None."""

    kind: Literal["nli", "llm", "fake"]
    model: str | None = None  # llm only
    supported_threshold: float | None = None  # nli/fake only
    misattributed_threshold: float | None = None
    multilingual: MultilingualVerifyConfig | None = None

    @classmethod
    def from_normalized(cls, body: dict[str, Any]) -> "VerifyConfig":
        sub = body.get("multilingual")
        return cls(
            kind=body["kind"],
            model=body.get("model"),
            supported_threshold=body.get("supported_threshold"),
            misattributed_threshold=body.get("misattributed_threshold"),
            multilingual=MultilingualVerifyConfig(**sub) if sub is not None else None,
        )

    def to_body(self) -> dict[str, Any]:
        out = _present(
            kind=self.kind,
            model=self.model,
            supported_threshold=self.supported_threshold,
            misattributed_threshold=self.misattributed_threshold,
        )
        if self.multilingual is not None:
            m = self.multilingual
            out["multilingual"] = _present(
                kind=m.kind,
                model=m.model,
                supported_threshold=m.supported_threshold,
                misattributed_threshold=m.misattributed_threshold,
            )
        return out


@dataclass(frozen=True, slots=True, kw_only=True)
class RetrievalConfig:
    """The retrieval part of a normalized config body (ADR-0035); inapplicable keys are None."""

    retriever: Retriever
    k: int  # retrieval_k: length of the final ranking
    budget_tokens: int
    bm25_k1: float | None = None
    bm25_b: float | None = None
    bm25_stopwords: Stopwords | None = None
    vector_k: int | None = None
    bm25_k: int | None = None
    rrf_k: int | None = None
    rerank: RerankConfig | None = None  # None: not configured (same as disabled)
    language_floor: LanguageFloorConfig | None = None  # None: not configured (same as disabled)

    @classmethod
    def from_normalized(cls, body: dict[str, Any]) -> "RetrievalConfig":
        """Build from a body already returned by ``normalize_pipeline_config``."""
        return cls(
            retriever=cast(Retriever, body["retriever"]),
            k=body["retrieval_k"],
            budget_tokens=body["budget_tokens"],
            bm25_k1=body.get("bm25_k1"),
            bm25_b=body.get("bm25_b"),
            bm25_stopwords=body.get("bm25_stopwords"),
            vector_k=body.get("vector_k"),
            bm25_k=body.get("bm25_k"),
            rrf_k=body.get("rrf_k"),
            rerank=RerankConfig(**body["rerank"]) if "rerank" in body else None,
            language_floor=(
                LanguageFloorConfig(**body["language_floor"]) if "language_floor" in body else None
            ),
        )

    def to_body(self) -> dict[str, Any]:
        """The retrieval keys of the normalized body (None keys omitted)."""
        out: dict[str, Any] = {
            "retriever": self.retriever,
            "retrieval_k": self.k,
            "budget_tokens": self.budget_tokens,
        }
        for key in ("bm25_k1", "bm25_b", "bm25_stopwords", "vector_k", "bm25_k", "rrf_k"):
            value = getattr(self, key)
            if value is not None:
                out[key] = value
        if self.rerank is not None:
            out["rerank"] = {
                "enabled": self.rerank.enabled,
                "top_n": self.rerank.top_n,
            }
        if self.language_floor is not None:
            out["language_floor"] = {
                "enabled": self.language_floor.enabled,
                "every": self.language_floor.every,
            }
        return out


@dataclass(frozen=True, slots=True, kw_only=True)
class ChatConfig:
    config_hash: str
    model: str
    retrieval: RetrievalConfig
    history_max_turns: int = 6
    history_max_tokens: int = 1000
    max_output_tokens: int = 600
    temperature: float = 0.0
    rewrite_enabled: bool | None = None  # None: block absent, no rewrite
    verify: VerifyConfig | None = None  # None: block absent (chat ignores it; it refuses a block)

    @property
    def retrieval_k(self) -> int:
        return self.retrieval.k

    @property
    def budget_tokens(self) -> int:
        return self.retrieval.budget_tokens

    def to_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            **self.retrieval.to_body(),
            "history_max_turns": self.history_max_turns,
            "history_max_tokens": self.history_max_tokens,
            "max_output_tokens": self.max_output_tokens,
            "temperature": self.temperature,
        }
        if self.rewrite_enabled is not None:
            body["rewrite"] = {"enabled": self.rewrite_enabled}
        if self.verify is not None:
            body["verify"] = self.verify.to_body()
        return body

    @classmethod
    def from_body(cls, body: dict[str, Any], config_hash: str) -> "ChatConfig":
        """Strict: an unknown key, a missing ``model`` or a wrong type raises ValueError."""
        merged = normalize_pipeline_config(body)
        model = merged.get("model")
        if model is None:
            raise ValueError("model must be a non-empty string")
        return cls(
            config_hash=config_hash,
            model=model,
            retrieval=RetrievalConfig.from_normalized(merged),
            history_max_turns=merged["history_max_turns"],
            history_max_tokens=merged["history_max_tokens"],
            max_output_tokens=merged["max_output_tokens"],
            temperature=merged["temperature"],
            rewrite_enabled=merged["rewrite"]["enabled"] if "rewrite" in merged else None,
            verify=VerifyConfig.from_normalized(merged["verify"]) if "verify" in merged else None,
        )
