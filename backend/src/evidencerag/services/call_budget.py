"""The uncached-call budget shared by answer runs and judges (ADR-0040 §6).

Cache hits never count. The cap is checked *before* each call (``exhausted``), so a run at
``cap - 1`` makes exactly one more call. Consecutive failures trip the budget too
(``tripped``); a success resets them. A stopped run resumes by running again: cached items
replay for free.
"""

from dataclasses import dataclass

DEFAULT_MAX_LLM_CALLS = 200  # project-wide rule: no paid APIs, 200 uncached calls per run
MAX_CONSECUTIVE_FAILURES = 5


@dataclass(slots=True)
class CallBudget:
    cap: int = DEFAULT_MAX_LLM_CALLS
    max_consecutive: int = MAX_CONSECUTIVE_FAILURES
    used: int = 0  # uncached calls made so far
    consecutive: int = 0  # failures since the last success

    @property
    def exhausted(self) -> bool:
        return self.used >= self.cap

    @property
    def tripped(self) -> bool:
        return self.consecutive >= self.max_consecutive

    def count(self, cache_hit: bool) -> None:
        if not cache_hit:
            self.used += 1

    def success(self) -> None:
        self.consecutive = 0

    def failure(self) -> None:
        self.consecutive += 1
