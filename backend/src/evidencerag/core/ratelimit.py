"""In-memory token-bucket rate limiter. Pure: time comes from an injected clock."""

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

_PRUNE_ABOVE = 10_000  # buckets kept before idle (full) ones are dropped


@dataclass(frozen=True)
class Rate:
    """``per_minute`` requests per minute; the bucket holds one minute of burst."""

    per_minute: int

    def __post_init__(self) -> None:
        if self.per_minute < 1:
            raise ValueError("per_minute must be >= 1")

    @property
    def capacity(self) -> float:
        return float(self.per_minute)

    @property
    def refill_per_s(self) -> float:
        return self.per_minute / 60.0


class TokenBucketLimiter:
    """One bucket per (client, category). Not thread-safe: call from the event loop only."""

    def __init__(self, rates: Mapping[str, Rate], clock: Callable[[], float]) -> None:
        self._rates = dict(rates)
        self._clock = clock
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}  # -> (tokens, updated_at)

    def acquire(self, client: str, category: str) -> float:
        """Take one token. Returns 0.0 when allowed, else seconds until a token is available."""
        rate = self._rates[category]
        now = self._clock()
        tokens, updated = self._buckets.get((client, category), (rate.capacity, now))
        tokens = min(rate.capacity, tokens + max(0.0, now - updated) * rate.refill_per_s)
        if tokens >= 1.0:
            self._buckets[(client, category)] = (tokens - 1.0, now)
            if len(self._buckets) > _PRUNE_ABOVE:
                self._prune(now)
            return 0.0
        self._buckets[(client, category)] = (tokens, now)
        return (1.0 - tokens) / rate.refill_per_s

    def _prune(self, now: float) -> None:
        for (client, category), (tokens, updated) in list(self._buckets.items()):
            rate = self._rates[category]
            if tokens + (now - updated) * rate.refill_per_s >= rate.capacity:
                del self._buckets[(client, category)]


def retry_after_seconds(wait_s: float) -> int:
    """Whole seconds for a Retry-After header (at least 1)."""
    return max(1, math.ceil(wait_s))
