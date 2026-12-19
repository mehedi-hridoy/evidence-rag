"""Shared parser post-steps: NFC normalisation and the legacy Bangla encoding guard.

NFC runs inside each parser's own normalisation, BEFORE any section offset is computed, so
``text[start:end]`` always round-trips. It never touches ``content_hash`` (that is the sha256 of
the raw upload bytes, ADR-0025): duplicate detection is unchanged. Only the stored ``text`` (and
so chunk offsets) can differ, and only for input that was not already NFC.

Legacy guard. Bijoy/SutonnyMJ typed Bangla in ASCII-mapped fonts, so extraction yields Latin
mojibake (``Avgvi †evb``). Two conservative signals, either rejects:

1. PDF fonts: among a page's non-space glyphs, at least ``FONT_RATIO`` (and at least
   ``MIN_FONT_CHARS``) are Latin-range glyphs (``ord < 0x100`` or in ``BIJOY_MARKS``, where
   legacy fonts put their glyphs) drawn in a font named like ``sutonny`` or ``bijoy``. Real
   Bengali code points never count, so Unicode Bangla in a "SutonnyOMJ"-named font passes. A bare
   ``...MJ`` suffix is NOT a signal (``HGMJ-Regular``, ``Helvetica-BoldMJ`` are Latin fonts).
2. Text: Bijoy maps vowel signs and conjuncts onto cp1252 symbols. At least ``MIN_MARKS`` of
   the characters in ``BIJOY_MARKS`` making up at least ``MARK_RATIO`` of non-space characters,
   with under 1% real Bengali letters. Plain English, accented European text and Unicode
   Bangla have none of these symbols at that density. PDFs run this once on the whole
   document text, not per page (a short page with footnote daggers must not trip it).
"""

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


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def is_legacy_font(fontname: str) -> bool:
    low = fontname.rsplit("+", 1)[-1].lower()
    return "sutonny" in low or "bijoy" in low


def looks_like_legacy_text(text: str) -> bool:
    chars = [c for c in text if not c.isspace()]
    if len(chars) < MIN_MARKS:
        return False
    marks = sum(c in BIJOY_MARKS for c in chars)
    bengali = sum(ord(c) in _BENGALI for c in chars)
    return marks >= MIN_MARKS and marks / len(chars) >= MARK_RATIO and bengali / len(chars) < 0.01


def check_fonts(glyphs: Iterable[tuple[str, str]]) -> None:
    """``glyphs`` is ``(fontname, char)`` per character. Raises ``LegacyBangla``."""
    total = legacy = 0
    for name, ch in glyphs:
        if not ch.strip():  # ``ch`` may be a multi-char token such as "(cid:12)"
            continue
        total += 1
        legacy += all(ord(c) < 0x100 or c in BIJOY_MARKS for c in ch) and is_legacy_font(name)
    if total >= MIN_FONT_CHARS and legacy / total >= FONT_RATIO:
        raise LegacyBangla(MESSAGE)


def check_text(text: str) -> None:
    if looks_like_legacy_text(text):
        raise LegacyBangla(MESSAGE)
