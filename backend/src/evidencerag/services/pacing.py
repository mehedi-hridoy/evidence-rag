"""Embedding at most so many passages a minute, across the process (ADR-0069 §6), so that
building an index leaves room for questions."""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable


class PassagePacer:
    def __init__(
        self,
        per_minute: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._sleep = sleep
        self._sent: deque[tuple[float, int]] = deque()  # the last 60 seconds
        self._lock = asyncio.Lock()

    async def __call__(self, n: int) -> None:
        """Return when ``n`` more passages fit. ``n`` must not exceed ``per_minute``."""
        async with self._lock:
            while True:
                now = self._clock()
                while self._sent and now - self._sent[0][0] >= 60.0:
                    self._sent.popleft()
                if not self._sent or sum(c for _, c in self._sent) + n <= self.per_minute:
                    self._sent.append((now, n))
                    return
                await self._sleep(60.0 - (now - self._sent[0][0]))
