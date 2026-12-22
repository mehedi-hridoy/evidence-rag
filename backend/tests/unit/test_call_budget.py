"""The shared uncached-call budget (ADR-0040 §6): hits are free, the cap is checked first."""

from evidencerag.services.call_budget import DEFAULT_MAX_LLM_CALLS, CallBudget


def test_default_cap_is_200() -> None:
    assert DEFAULT_MAX_LLM_CALLS == 200
    assert CallBudget().cap == 200


def test_cache_hits_do_not_count() -> None:
    b = CallBudget(cap=2)
    for _ in range(10):
        b.count(cache_hit=True)
    assert (b.used, b.exhausted) == (0, False)


def test_at_cap_minus_one_exactly_one_more_call_is_allowed() -> None:
    b = CallBudget(cap=3)
    made = 0
    while not b.exhausted:  # the check precedes each call
        b.count(cache_hit=False)
        made += 1
    assert (made, b.used) == (3, 3)
    b = CallBudget(cap=3, used=2)
    assert not b.exhausted
    b.count(cache_hit=False)
    assert b.exhausted


def test_five_consecutive_failures_trip_and_a_success_resets() -> None:
    b = CallBudget()
    for _ in range(4):
        b.failure()
    assert not b.tripped
    b.success()
    for _ in range(4):
        b.failure()
    assert not b.tripped
    b.failure()
    assert b.tripped
