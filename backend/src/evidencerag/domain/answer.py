"""Answer-level constants (ADR-0032 §6)."""

LLM_SEED = 42  # fixed sampling seed for every LLM request (ADR-0041 §3); part of cache keys


def attempt_seed(attempt: int) -> int:
    """Seed of the ``attempt``-th generation of one message: 0 is the first answer, each
    regenerate adds one, so regenerates differ yet stay reproducible (CHAT-6, ADR-0041 §3)."""
    return LLM_SEED + attempt


ABSTAIN_PHRASE = "I could not find this in your documents."
