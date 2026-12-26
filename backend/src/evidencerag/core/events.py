"""SSE events and the in-memory replay log (ADR-0031). Pure.

``payload()`` excludes ``seq``; the log assigns it and the SSE layer writes it first.
Heartbeats are written by the SSE layer only and are not events here.
"""

from dataclasses import dataclass
from typing import Any, ClassVar, Protocol


class Event(Protocol):
    type: ClassVar[str]

    def payload(self) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class GenerationStarted:
    type: ClassVar[str] = "generation.started"
    generation_id: str
    message_id: str

    def payload(self) -> dict[str, Any]:
        return {"generation_id": self.generation_id, "message_id": self.message_id}


@dataclass(frozen=True, slots=True)
class RetrievalCompleted:
    type: ClassVar[str] = "retrieval.completed"
    ms: float
    chunks: tuple[dict[str, Any], ...]
    # For the live view (ADR-0057): what was searched, with which text, and everything ranked.
    build_id: str
    query: str
    rewrite: dict[str, Any] | None
    candidates: tuple[dict[str, Any], ...]
    general: bool = False  # answered without the files (ADR-0065)

    def payload(self) -> dict[str, Any]:
        return {
            "ms": self.ms,
            "chunks": list(self.chunks),
            "build_id": self.build_id,
            "query": self.query,
            "rewrite": self.rewrite,
            "candidates": list(self.candidates),
            "general": self.general,
        }


@dataclass(frozen=True, slots=True)
class MessageDelta:
    type: ClassVar[str] = "message.delta"
    text: str

    def payload(self) -> dict[str, Any]:
        return {"text": self.text}


@dataclass(frozen=True, slots=True)
class MessageCompleted:
    type: ClassVar[str] = "message.completed"
    finish_reason: str
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    text_length: int

    def payload(self) -> dict[str, Any]:
        return {
            "finish_reason": self.finish_reason,
            "usage": {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens},
            "cost_usd": self.cost_usd,
            "text_length": self.text_length,
        }


@dataclass(frozen=True, slots=True)
class VerificationCompleted:
    type: ClassVar[str] = "verification.completed"
    sentences: tuple[dict[str, Any], ...]
    verifier: str = "none"
    # "verifier_unavailable" (outage) or "unsupported_language" (policy); verdicts stay null
    error: str | None = None

    def payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {"verifier": self.verifier, "sentences": list(self.sentences)}
        if self.error is not None:
            out["error"] = self.error
        return out


@dataclass(frozen=True, slots=True)
class GenerationCancelled:
    type: ClassVar[str] = "generation.cancelled"
    partial_length: int

    def payload(self) -> dict[str, Any]:
        return {"partial_length": self.partial_length}


@dataclass(frozen=True, slots=True)
class GenerationFailed:
    type: ClassVar[str] = "generation.failed"
    code: str
    message: str
    retryable: bool
    partial_length: int

    def payload(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "partial_length": self.partial_length,
        }


TERMINAL_TYPES = frozenset(
    {VerificationCompleted.type, GenerationCancelled.type, GenerationFailed.type}
)


def is_terminal(event: Event) -> bool:
    return event.type in TERMINAL_TYPES


class EventLog:
    """Append-only log; ``seq`` starts at 1 and has no gaps. Single writer, so no locking."""

    def __init__(self) -> None:
        self._events: list[Event] = []
        self._closed = False

    @property
    def last_seq(self) -> int:
        return len(self._events)

    @property
    def closed(self) -> bool:
        return self._closed

    def append(self, event: Event) -> int:
        if self._closed:
            raise RuntimeError("event log is closed")
        self._events.append(event)
        return len(self._events)

    def since(self, after: int) -> list[tuple[int, Event]]:
        """Events with ``seq > after`` in order. ``after`` below 0 counts as 0."""
        start = max(after, 0)
        return [(start + i + 1, ev) for i, ev in enumerate(self._events[start:])]

    def close(self) -> None:
        self._closed = True
