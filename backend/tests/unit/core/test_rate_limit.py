import pytest

from evidencerag.core.rate_limit import Rate, TokenBucketLimiter, retry_after_seconds


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _limiter(per_minute: int = 6) -> tuple[TokenBucketLimiter, Clock]:
    clock = Clock()
    return TokenBucketLimiter({"a": Rate(per_minute), "b": Rate(2)}), clock


def test_burst_up_to_capacity_then_blocked() -> None:
    limiter, clock = _limiter(6)
    assert [limiter.acquire("c", "a", clock.now) for _ in range(6)] == [0.0] * 6
    # 6/min = 0.1 token/s; empty bucket needs 10 s for one token.
    assert limiter.acquire("c", "a", clock.now) == pytest.approx(10.0)


def test_refills_over_time() -> None:
    limiter, clock = _limiter(6)
    for _ in range(6):
        limiter.acquire("c", "a", clock.now)
    clock.now += 10.0  # exactly one token back
    assert limiter.acquire("c", "a", clock.now) == 0.0
    assert limiter.acquire("c", "a", clock.now) > 0


def test_partial_refill_reports_remaining_wait() -> None:
    limiter, clock = _limiter(6)
    for _ in range(6):
        limiter.acquire("c", "a", clock.now)
    clock.now += 4.0  # 0.4 token; needs 0.6 more = 6 s
    assert limiter.acquire("c", "a", clock.now) == pytest.approx(6.0)


def test_refill_is_capped_at_capacity() -> None:
    limiter, clock = _limiter(6)
    limiter.acquire("c", "a", clock.now)
    clock.now += 10_000
    assert [limiter.acquire("c", "a", clock.now) for _ in range(6)] == [0.0] * 6
    assert limiter.acquire("c", "a", clock.now) > 0


def test_clients_and_categories_are_independent() -> None:
    limiter, clock = _limiter()
    assert [limiter.acquire("c1", "b", clock.now) for _ in range(2)] == [0.0, 0.0]
    assert limiter.acquire("c1", "b", clock.now) > 0
    assert limiter.acquire("c2", "b", clock.now) == 0.0
    assert limiter.acquire("c1", "a", clock.now) == 0.0


def test_rejected_calls_do_not_consume_tokens() -> None:
    limiter, clock = _limiter(6)
    for _ in range(10):
        limiter.acquire("c", "a", clock.now)
    clock.now += 10.0
    assert limiter.acquire("c", "a", clock.now) == 0.0


def test_rate_validation_and_retry_after_rounding() -> None:
    with pytest.raises(ValueError):
        Rate(0)
    assert retry_after_seconds(0.2) == 1
    assert retry_after_seconds(10.0) == 10
    assert retry_after_seconds(10.1) == 11


def test_idle_buckets_are_pruned_beyond_the_cap() -> None:
    import evidencerag.core.rate_limit as rl

    limiter, clock = _limiter()
    limiter.acquire("old", "a", clock.now)
    clock.now += 601
    old_cap = rl._PRUNE_ABOVE
    rl._PRUNE_ABOVE = 1
    try:
        limiter.acquire("new", "a", clock.now)
    finally:
        rl._PRUNE_ABOVE = old_cap
    assert ("old", "a") not in limiter._buckets
    assert ("new", "a") in limiter._buckets
