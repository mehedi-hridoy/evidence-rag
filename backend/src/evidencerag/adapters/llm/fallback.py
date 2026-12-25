"""A second model for when the first is full or down (ADR-0066). Chat only, never evaluation."""

import time
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import replace
from typing import Any

import structlog

from evidencerag.core.llm import (
    Completion,
    Delta,
    LLMClient,
    LLMError,
    LLMRateLimitError,
    Message,
)

log = structlog.get_logger("evidencerag.llm")

# A free tier has limits per minute and per day, and does not say which one was reached.
RATE_LIMIT_PAUSE_S = 60.0


class FallbackLLMClient:
    """Asks ``primary``; if it fails in a way that may pass (rate limit, outage, timeout) before
    any text, asks ``backup`` with its own model. After a rate limit, ``primary`` rests for
    ``pause_s``. The last delta names the backup model when it answered."""

    def __init__(
        self,
        primary: LLMClient,
        backup: LLMClient,
        backup_model: str,
        *,
        pause_s: float = RATE_LIMIT_PAUSE_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._primary = primary
        self._backup = backup
        self._backup_model = backup_model
        self._pause_s = pause_s
        self._clock = clock
        self._resting_until = float("-inf")

    async def stream(
        self, messages: list[Message], model: str, **options: Any
    ) -> AsyncGenerator[Delta, None]:
        if self._clock() >= self._resting_until:
            begun = False
            try:
                async with aclosing(self._primary.stream(messages, model, **options)) as deltas:
                    async for delta in deltas:
                        begun = begun or bool(delta.text)
                        yield delta
                return
            except LLMError as exc:
                if begun or not exc.retryable:
                    raise
                if isinstance(exc, LLMRateLimitError):
                    self._resting_until = self._clock() + self._pause_s
                log.warning("llm.fallback", model=model, backup=self._backup_model, code=exc.code)
        async with aclosing(self._backup.stream(messages, self._backup_model, **options)) as deltas:
            async for delta in deltas:
                if delta.finish_reason is not None:
                    delta = replace(delta, model=self._backup_model)
                yield delta

    async def complete(self, messages: list[Message], model: str, **options: Any) -> Completion:
        text = ""
        final = Delta()
        async with aclosing(self.stream(messages, model, **options)) as deltas:
            async for delta in deltas:
                text += delta.text
                if delta.finish_reason is not None:
                    final = delta
        return Completion(
            text, final.model or model, final.usage, final.finish_reason, final.cost_usd
        )
