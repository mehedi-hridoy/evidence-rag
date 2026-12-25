"""Script-based language detection (ADR-0040, ANS-2). Pure. Agent-written core (waiver)."""

import re
from collections.abc import Sequence
from typing import Literal

Language = Literal["en", "bn", "other"]

# Bengali letters at or above this share of all letters make the text "bn" (design brief).
BENGALI_SHARE = 0.3
# Latin letters above this share make it "en".
LATIN_MAJORITY = 0.5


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


def has_bengali(text: str) -> bool:
    """True if any letter is Bengali-script (``"পদ্মা সেতু"`` inside English text counts).

    Letterless text (digits, punctuation, tables of numbers) is False: for routing (#145),
    chunks without letters must be ignored, not treated as English.
    """
    return any(ch.isalpha() and _is_bengali(ch) for ch in text)


def text_language(text: str) -> Language:
    """``"bn"`` if Bengali-script letters are at least 30% of all letters, else ``"en"`` if
    Latin-script letters are more than half, else ``"other"``.

    Only letters (``str.isalpha``) count: digits, punctuation, spaces and combining marks are
    ignored, and letters of any other script (Devanagari, Arabic, ...) count against both.
    Empty, digits-only or punctuation-only text has no letters and is ``"other"``; callers
    routing on language (#145) must ignore such letterless chunks rather than rely on this.
    Latin script stands in for English (no further language ID). The low Bengali threshold
    means Bangla text with English terms ("আমি API key চাই") is still ``"bn"``.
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
    if bn / letters >= BENGALI_SHARE:
        return "bn"
    if latin / letters > LATIN_MAJORITY:
        return "en"
    return "other"


def evidence_language(quotes: Sequence[str]) -> Language | None:
    """Language of a question's gold evidence: ``text_language`` of the quotes joined by
    newlines, so one rule decides (ADR-0040 §11). ``None`` when there are no quotes
    (unanswerable question); letterless quotes give ``"other"``.
    """
    if not quotes:
        return None
    return text_language("\n".join(quotes))


# Words that mark Bangla typed in Latin letters.
_BANGLISH = frozenset(
    re.findall(
        r"\w+",
        """ke ki kobe kothay keno kivabe kibhabe koto kon kar er theke jonno hoy hoyeche hoise
        hoyechilo chilo silo ache ase korte kore koren korechilo korse dise diyeche diyechilo dao
        den bolo bolen bolun amar amake tumi apni tar ei eta oi ota mash bochor shohor boi lekha
        niye kotha shomporke somporke ebong kintu nai nei parbo jabe hobe ami jante chai
        din koyta kothai""",
    )
)
# Also English words, names or abbreviations ("What is the ER ETA?"): not enough on their own.
_AMBIGUOUS = frozenset({"er", "eta", "ota", "den", "tar", "kar", "mash", "ache", "din", "chai"})


def is_banglish(text: str) -> bool:
    """Bangla typed in Latin letters: "kevin ke koto mash er jail dise". At least two marked words
    that make up a third of the text, one of them not also English."""
    words = re.findall(r"[a-z]+", text.casefold())
    marked = [w for w in words if w in _BANGLISH]
    return (
        len(set(marked)) >= 2
        and not _AMBIGUOUS.issuperset(marked)
        and 3 * len(marked) >= len(words)
    )
