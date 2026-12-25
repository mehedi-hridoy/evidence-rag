"""A second model for when the first is full or down (ADR-0066). Chat only, never evaluation."""

import asyncio
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import replace
from typing import Any

import structlog

from evidencerag.core.llm import (
    Completion,
    Delta,
    LLMAccessError,
    LLMClient,
    LLMError,
    Message,
)

log = structlog.get_logger("evidencerag.llm")

# A free tier has limits per minute and per day, and does not say which one was reached.
PAUSE_S = 60.0
# Callers with short deadlines (rewrite 10 s, route 15 s) cancel a model that hangs, so no error
# is seen here. A call cancelled after this long without any text counts as a hang.
HANG_S = 8.0


class FallbackLLMClient:
    """Asks ``primary``; if it is full, down, too slow or refuses the key or model, and has sent
    no text, asks ``backup`` with its own model. ``primary`` then rests for ``pause_s``. Every
    delta of the backup names its model."""

    def __init__(
        self,
        primary: LLMClient,
        backup: LLMClient,
        backup_model: str,
        *,
        pause_s: float = PAUSE_S,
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
        started = self._clock()
        if started >= self._resting_until:
            begun = False
            try:
                async with aclosing(self._primary.stream(messages, model, **options)) as deltas:
                    async for delta in deltas:
                        begun = begun or bool(delta.text)
                        yield delta
                return
            except asyncio.CancelledError:
                if not begun and self._clock() - started >= HANG_S:
                    self._rest()
                    log.warning("llm.primary_hung", model=model)
                raise
            except LLMError as exc:
                if begun or not (exc.retryable or isinstance(exc, LLMAccessError)):
                    raise
                self._rest()
                log.warning("llm.fallback", model=model, backup=self._backup_model, code=exc.code)
        async with aclosing(self._backup.stream(messages, self._backup_model, **options)) as deltas:
            async for delta in deltas:
                yield replace(delta, model=self._backup_model)

    def _rest(self) -> None:
        self._resting_until = self._clock() + self._pause_s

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
