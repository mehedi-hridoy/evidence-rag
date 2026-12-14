"""Script-based language detection (ADR-0040, ANS-2). Pure. Agent-written core (waiver)."""

from typing import Literal

Language = Literal["en", "bn", "other"]

# A strict majority of all letters decides; exactly half is not a majority.
MAJORITY = 0.5


def _is_bengali(ch: str) -> bool:
    return "ঀ" <= ch <= "৿"


def _is_latin(ch: str) -> bool:
    o = ord(ch)
    return (
        "a" <= ch <= "z"
        or "A" <= ch <= "Z"
        or 0xC0 <= o <= 0x24F  # Latin-1 Supplement letters, Latin Extended-A/B
        or 0x1E00 <= o <= 0x1EFF  # Latin Extended Additional
    )


def text_language(text: str) -> Language:
    """``"bn"`` if more than half of the letters are Bengali-script, ``"en"`` if more than half
    are Latin-script, else ``"other"``.

    Only letters (``str.isalpha``) count: digits, punctuation, spaces and combining marks are
    ignored, and letters of any other script (Devanagari, Arabic, ...) count against both.
    Empty, digits-only or punctuation-only text has no letters and is ``"other"``. Latin script
    stands in for English (no further language ID). Mixed text goes to the majority script; an
    exact 50/50 split is ``"other"``.
    """
    letters = bn = latin = 0
    for ch in text:
        if not ch.isalpha():
            continue
        letters += 1
        if _is_bengali(ch):
            bn += 1
        elif _is_latin(ch):
            latin += 1
    if letters == 0:
        return "other"
    if bn / letters > MAJORITY:
        return "bn"
    if latin / letters > MAJORITY:
        return "en"
    return "other"
