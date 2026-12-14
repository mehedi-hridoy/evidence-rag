"""Shared parser post-steps: NFC normalisation and the legacy Bangla encoding guard.

NFC runs inside each parser's own normalisation, BEFORE any section offset is computed, so
``text[start:end]`` always round-trips. It never touches ``content_hash`` (that is the sha256 of
the raw upload bytes, ADR-0025): duplicate detection is unchanged. Only the stored ``text`` (and
so chunk offsets) can differ, and only for input that was not already NFC.

Legacy guard. Bijoy/SutonnyMJ typed Bangla in ASCII-mapped fonts, so extraction yields Latin
mojibake (``Avgvi †evb``). Two conservative signals, either rejects:

1. PDF fonts: at least ``MIN_FONT_CHARS`` non-space characters and at least
   ``FONT_RATIO`` of them drawn in a font whose name (subset prefix removed) contains
   ``sutonny`` or ``bijoy`` (any case) or ends with ``MJ`` after a letter (e.g. ``RupaliMJ``).
2. Text: Bijoy maps vowel signs and conjuncts onto cp1252 symbols. At least ``MIN_MARKS`` of
   the characters in ``BIJOY_MARKS`` making up at least ``MARK_RATIO`` of non-space characters,
   with under 1% real Bengali letters. Plain English, accented European text and Unicode
   Bangla have none of these symbols at that density.
"""

import re
import unicodedata
from collections.abc import Iterable

from evidencerag.domain.document import LegacyBangla

MESSAGE = (
    "Bangla text uses a legacy non-Unicode encoding (Bijoy/SutonnyMJ); "
    "convert it to Unicode and upload again"
)

BIJOY_MARKS = frozenset("†‡ˆ‰Š‹Œœ¨ªŸÿ")
MIN_MARKS = 5
MARK_RATIO = 0.02
MIN_FONT_CHARS = 10
FONT_RATIO = 0.2
_BENGALI = range(0x0980, 0x09FF + 1)
_MJ_SUFFIX = re.compile(r"[A-Za-z]MJ(?:$|[-,_ ])")  # case-sensitive: avoids "...mj" words


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def is_legacy_font(fontname: str) -> bool:
    name = fontname.rsplit("+", 1)[-1]
    low = name.lower()
    return "sutonny" in low or "bijoy" in low or _MJ_SUFFIX.search(name) is not None


def looks_like_legacy_text(text: str) -> bool:
    chars = [c for c in text if not c.isspace()]
    if len(chars) < MIN_MARKS:
        return False
    marks = sum(c in BIJOY_MARKS for c in chars)
    bengali = sum(ord(c) in _BENGALI for c in chars)
    return marks >= MIN_MARKS and marks / len(chars) >= MARK_RATIO and bengali / len(chars) < 0.01


def check_fonts(fontnames: Iterable[str]) -> None:
    """``fontnames`` has one entry per non-space character. Raises ``LegacyBangla``."""
    total = legacy = 0
    for name in fontnames:
        total += 1
        legacy += is_legacy_font(name)
    if total >= MIN_FONT_CHARS and legacy >= 1 and legacy / total >= FONT_RATIO:
        raise LegacyBangla(MESSAGE)


def check_text(text: str) -> None:
    if looks_like_legacy_text(text):
        raise LegacyBangla(MESSAGE)
