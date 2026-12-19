"""Answer-level constants (ADR-0032 §6, ADR-0040/0041)."""

import re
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


_MARKER_RE = re.compile(r"\s*\[c\d+\]")
_QUOTES = "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb"
_TERMINAL = ".\u0964"  # full stop, danda


def normalise_abstention(text: str) -> str:
    """Canonical form for comparing an answer with an abstain phrase (ADR-0040 §10).

    Removes ``[cN]`` markers, NFC, casefold, collapses whitespace, trims surrounding quotes
    (straight, curly, guillemets) and the final ``.`` or ``।``.
    """
    t = unicodedata.normalize("NFC", _MARKER_RE.sub("", text)).casefold()
    t = " ".join(t.split()).strip(_QUOTES + " ")
    t = t.rstrip(_TERMINAL).rstrip()
    return t.strip(_QUOTES + " ")


_NORMALISED_PHRASES = frozenset(normalise_abstention(p) for p in ABSTAIN_PHRASES.values())


def is_abstention(text: str) -> bool:
    """True when the whole answer is one abstain phrase after ``normalise_abstention``.

    A phrase together with any other sentence is not an abstention.
    """
    return normalise_abstention(text) in _NORMALISED_PHRASES
