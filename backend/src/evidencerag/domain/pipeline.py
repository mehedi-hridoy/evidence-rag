"""The shared pipeline-config contract (ADR-0033).

``normalize_pipeline_config`` is the one strict parser (chat, runs, YAML). Its output is what is
stored in ``pipeline_configs`` and hashed. ``ChatConfig`` is the typed view chat uses.
"""

from dataclasses import dataclass
from typing import Any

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
_KEYS = frozenset({*DEFAULTS, "model"})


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
    merged = {**DEFAULTS, **body}
    for key in _INT_KEYS:
        value = merged[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{key} must be an integer >= 1")
    temp = merged["temperature"]
    if isinstance(temp, bool) or not isinstance(temp, int | float) or not 0 <= temp <= 2:
        raise ValueError("temperature must be a number between 0 and 2")
    merged["temperature"] = float(temp)
    if "model" in merged and (not isinstance(merged["model"], str) or not merged["model"].strip()):
        raise ValueError("model must be a non-empty string")
    return merged


def normalized_config_hash(body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """``(normalized body, pipeline_config_hash(normalized body))`` (ADR-0028 §1)."""
    normalized = normalize_pipeline_config(body)
    return normalized, pipeline_config_hash(normalized)


@dataclass(frozen=True, slots=True, kw_only=True)
class ChatConfig:
    config_hash: str
    model: str
    retrieval_k: int = 20
    budget_tokens: int = 2000
    history_max_turns: int = 6
    history_max_tokens: int = 1000
    max_output_tokens: int = 600
    temperature: float = 0.0

    def to_body(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "retrieval_k": self.retrieval_k,
            "budget_tokens": self.budget_tokens,
            "history_max_turns": self.history_max_turns,
            "history_max_tokens": self.history_max_tokens,
            "max_output_tokens": self.max_output_tokens,
            "temperature": self.temperature,
        }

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
            retrieval_k=merged["retrieval_k"],
            budget_tokens=merged["budget_tokens"],
            history_max_turns=merged["history_max_turns"],
            history_max_tokens=merged["history_max_tokens"],
            max_output_tokens=merged["max_output_tokens"],
            temperature=merged["temperature"],
        )
