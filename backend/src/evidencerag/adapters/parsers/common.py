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
2. Text: Bijoy maps vowel signs and conjuncts onto cp1252 symbols inside words
   (``†Zvgv‡K``). A window of ``WINDOW`` consecutive lines (or the whole text) is legacy when it
   has at least ``MIN_WORDS`` Bijoy words (a word with a mark directly before an ASCII letter,
   so ``Smith†`` and ``Fig. 2‡`` do not count), marks at >= ``MARK_RATIO`` (5%; real Bijoy
   measures about 8.8%) of its non-space characters, and under 1% Bengali letters. Windows
   catch a Bijoy paragraph inside an English document. PDFs run this on the joined text.
"""

import unicodedata
from collections.abc import Iterable

from evidencerag.domain.document import LegacyBangla

MESSAGE = (
    "Bangla text uses a legacy non-Unicode encoding (Bijoy/SutonnyMJ); "
    "convert it to Unicode and upload again"
)

BIJOY_MARKS = frozenset("†‡ˆ‰Š‹Œœ¨ªŸÿ")
# Marks that are also real letters elsewhere (French œ, Czech Š, ...) never make a Bijoy word.
_WORD_MARKS = BIJOY_MARKS - frozenset("ŠŒœŸÿ")
MIN_WORDS = 5
WINDOW = 3
MARK_RATIO = 0.05
MIN_FONT_CHARS = 10
FONT_RATIO = 0.2
_BENGALI = range(0x0980, 0x09FF + 1)


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def is_legacy_font(fontname: str) -> bool:
    low = fontname.rsplit("+", 1)[-1].lower()
    return "sutonny" in low or "bijoy" in low


def _is_bijoy_word(word: str) -> bool:
    return any(
        c in _WORD_MARKS and i + 1 < len(word) and word[i + 1].isascii() and word[i + 1].isalpha()
        for i, c in enumerate(word)
    )


def _line_stats(line: str) -> tuple[int, int, int, int]:
    """(non-space chars, marks, Bijoy words, Bengali chars)."""
    chars = [c for c in line if not c.isspace()]
    return (
        len(chars),
        sum(c in BIJOY_MARKS for c in chars),
        sum(_is_bijoy_word(w) for w in line.split()),
        sum(ord(c) in _BENGALI for c in chars),
    )


def _legacy(stats: tuple[int, int, int, int]) -> bool:
    n, marks, words, bengali = stats
    return n > 0 and words >= MIN_WORDS and marks / n >= MARK_RATIO and bengali / n < 0.01


def looks_like_legacy_text(text: str) -> bool:
    per_line = [_line_stats(line) for line in text.split("\n")]
    if _legacy(tuple(map(sum, zip(*per_line, strict=True)))):  # type: ignore[arg-type]
        return True
    return any(
        _legacy(tuple(map(sum, zip(*per_line[i : i + WINDOW], strict=True))))  # type: ignore[arg-type]
        for i in range(max(1, len(per_line) - WINDOW + 1))
    )


def check_fonts(glyphs: Iterable[tuple[str, str]]) -> None:
    """``glyphs`` is ``(fontname, char)`` per character. Raises ``LegacyBangla``."""
    total = legacy = in_font = bengali = 0
    for name, ch in glyphs:
        if not ch.strip():  # ``ch`` may be a multi-char token such as "(cid:12)"
            continue
        total += 1
        if not is_legacy_font(name):
            continue
        in_font += 1
        if all(ord(c) in _BENGALI for c in ch):
            bengali += 1
        legacy += all(ord(c) < 0x100 or c in BIJOY_MARKS for c in ch)
    if (
        total >= MIN_FONT_CHARS
        and legacy / total >= FONT_RATIO
        and bengali / max(in_font, 1) < 0.01
    ):
        raise LegacyBangla(MESSAGE)


def check_text(text: str) -> None:
    if looks_like_legacy_text(text):
        raise LegacyBangla(MESSAGE)
