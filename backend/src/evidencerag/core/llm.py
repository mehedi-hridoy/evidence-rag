"""LLM port (PRD PLT-1). Pure: no I/O, implementations live in adapters."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any, Literal, Protocol

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True, slots=True)
class Delta:
    """One streamed chunk. Text deltas carry only ``text``; the stream ends with exactly one
    final item (empty text) carrying ``finish_reason``, ``usage`` and ``cost_usd``."""

    text: str = ""
    finish_reason: str | None = None
    usage: Usage | None = None
    cost_usd: float | None = None
    cache_hit: bool = False
    model: str | None = None  # set when another model than the requested one answered
    unseeded: bool = False  # the seed was left out of the request (ADR-0067)


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    model: str
    usage: Usage | None = None
    finish_reason: str | None = None
    cost_usd: float | None = None
    cache_hit: bool = False


class LLMError(Exception):
    """Base of all provider failures. ``retryable`` feeds the API error envelope."""

    code = "llm_error"
    retryable = False


class LLMRateLimitError(LLMError):
    code = "llm_rate_limited"
    retryable = True


class LLMProviderError(LLMError):
    """Provider 5xx, malformed stream, or connection failure."""

    code = "llm_provider_error"
    retryable = True


class LLMTimeoutError(LLMError):
    code = "llm_timeout"
    retryable = True


class LLMBadRequestError(LLMError):
    """4xx other than 429: retrying the same request cannot succeed."""

    code = "llm_bad_request"
    retryable = False


class LLMAccessError(LLMBadRequestError):
    """401, 403 or 404: the key or the model is refused, not this request."""


class LLMClient(Protocol):
    """Chat-completion client. ``stream`` raises typed ``LLMError`` subclasses.

    ``response_format`` is the OpenAI-style object (for example ``{"type": "json_schema", ...}``);
    None leaves the request unchanged.

    Cancelling the consumer (``aclose`` or task cancellation) must release the connection.
    """

    def stream(
        self,
        messages: list[Message],
        model: str,
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        seed: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> AsyncGenerator[Delta, None]: ...

    async def complete(
        self,
        messages: list[Message],
        model: str,
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        seed: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> Completion: ...
