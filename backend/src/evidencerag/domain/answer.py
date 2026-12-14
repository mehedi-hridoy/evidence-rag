"""Answer-level constants (ADR-0032 §6, ADR-0040/0041)."""

import unicodedata
from collections.abc import Mapping
from types import MappingProxyType

LLM_SEED = 42  # fixed sampling seed for every LLM request (ADR-0041 §3); part of cache keys


def attempt_seed(attempt: int) -> int:
    """Seed of the ``attempt``-th generation of one message: 0 is the first answer, each
    regenerate adds one, so regenerates differ yet stay reproducible (CHAT-6, ADR-0041 §3)."""
    return LLM_SEED + attempt


ABSTAIN_PHRASES: Mapping[str, str] = MappingProxyType(
    {
        "en": "I could not find this in your documents.",
        "bn": "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।",
    }
)
# Kept for the many existing callers: the English phrase (also the no-context default).
ABSTAIN_PHRASE = ABSTAIN_PHRASES["en"]


def _normalise(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


_NORMALISED_PHRASES = frozenset(_normalise(p) for p in ABSTAIN_PHRASES.values())


def is_abstention(text: str) -> bool:
    """True when the whole answer is one abstain phrase (strip, NFC, whitespace collapsed).

    A phrase followed or preceded by other text is not an abstention.
    """
    return _normalise(text) in _NORMALISED_PHRASES
