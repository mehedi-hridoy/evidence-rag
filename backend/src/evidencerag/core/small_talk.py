"""Whole-message small talk and its fixed replies (ADR-0050). Pure. Agent-written core (waiver).

Only the chat service uses this: the engine and the evaluation executor never import it.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

SMALL_TALK = "small_talk"  # finish_reason of a fixed reply
MAX_CHARS = 80  # of normalised text

Kind = Literal["greeting", "thanks", "identity"]
ReplyLanguage = Literal["en", "bn"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SmallTalk:
    kind: Kind
    language: ReplyLanguage
    reply: str


_APOSTROPHES = "'\u2018\u2019\u02bc`\u00b4"
_DROPPED = _APOSTROPHES + "\u200c\u200d"  # ZWNJ, ZWJ
_REPEATS = re.compile(r"(.)\1{2,}")


def _keep(ch: str) -> bool:
    """Letters, digits and combining marks (Bangla vowel signs are marks). Punctuation, symbols,
    emoji and the emoji variation selectors separate words."""
    category = unicodedata.category(ch)
    if category == "Me" or "\ufe00" <= ch <= "\ufe0f":
        return False
    return category[0] in "LNM"


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold()
    text = "".join(ch if _keep(ch) else " " for ch in text if ch not in _DROPPED)
    return " ".join(_REPEATS.sub(r"\1", text).split())


def _forms(*groups: str) -> list[str]:
    """Every combination of one ``|``-separated choice from each group, joined by spaces."""
    out = [""]
    for group in groups:
        out = [f"{head} {choice}".strip() for head in out for choice in group.split("|")]
    return out


_LEAD_INS = "can you tell me|could you tell me|please tell me|tell me|may i know|can i know"
_INDIRECT = (
    "your name|what your name is|what is your name|who you are|who are you"
    "|what you can do|what can you do|what you do"
)

# (kind, reply language, phrases). Kind None: an extra word, allowed only after a phrase.
_PHRASES: tuple[tuple[Kind | None, ReplyLanguage, list[str]], ...] = (
    (
        "greeting",
        "en",
        _forms(
            "hi|hello|hey|greetings|good morning|good afternoon|good evening|how are you"
            "|how are you doing|how is it going|whats up"
        ),
    ),
    (
        "greeting",
        "bn",
        [
            *_forms("হাই|হ্যালো|সালাম|আসসালামু আলাইকুম|নমস্কার|আদাব|শুভ সকাল|শুভ সন্ধ্যা"),
            *_forms("কেমন", "আছ|আছো|আছেন"),
            *_forms("কী|কি", "খবর"),
            *_forms(
                "salam|assalamu|assalamu alaikum|assalamualaikum|nomoskar|adab|shuvo sokal"
                "|ki khobor"
            ),
            *_forms("kemon", "acho|aso|achen|asen"),
        ],
    ),
    ("thanks", "en", _forms("thanks|thank you|thank you so much|thank you very much")),
    ("thanks", "en", _forms("thanks a lot|many thanks|thx")),
    ("thanks", "bn", _forms("ধন্যবাদ|অনেক ধন্যবাদ|dhonnobad|onek dhonnobad")),
    (
        "identity",
        "en",
        [
            *_forms(
                "who are you|what are you|what is your name|whats your name|your name"
                "|what can you do|what do you do|help"
            ),
            *_forms(_LEAD_INS, _INDIRECT),
        ],
    ),
    (
        "identity",
        "bn",
        [
            *_forms("তুমি|আপনি", "কে"),
            *_forms("তোমার|আপনার", "নাম", "কী|কি|বলো|বলুন"),
            *_forms("তুমি", "কী|কি", "করতে পারো"),
            *_forms("আপনি", "কী|কি", "করতে পারেন"),
            *_forms(
                "tumi ke|apni ke|tomar nam ki|apnar nam ki|tomar nam bolo|apnar nam bolun"
                "|tumi ki korte paro|apni ki korte paren"
            ),
        ],
    ),
    (None, "en", _forms("there|everyone|all|bro|sir|please")),
    (None, "bn", _forms("ভাই|ভাইয়া|আপু|বলো|বলুন|vai|bhai|vaiya|bhaiya|apu|bolo|bolun")),
)

# Keys pass through the same normaliser as messages (NFC splits the precomposed য়).
_TABLE: dict[tuple[str, ...], tuple[Kind | None, ReplyLanguage]] = {
    tuple(_normalise(phrase).split()): (kind, language)
    for kind, language, phrases in _PHRASES
    for phrase in phrases
}
_LONGEST = max(len(words) for words in _TABLE)

_REPLIES: dict[Kind, dict[ReplyLanguage, str]] = {
    "greeting": {
        "en": "Hello! I answer questions from your documents and show the source of each answer."
        " What would you like to know?",
        "bn": "হ্যালো! আমি আপনার নথি থেকে প্রশ্নের উত্তর দিই এবং প্রতিটি উত্তরের উৎস দেখাই।"
        " আপনি কী জানতে চান?",
    },
    "thanks": {
        "en": "You're welcome! I answer questions from your documents and show the sources."
        " What else would you like to know?",
        "bn": "আপনাকেও ধন্যবাদ! আমি আপনার নথি থেকে উৎসসহ প্রশ্নের উত্তর দিই। আর কী জানতে চান?",
    },
    "identity": {
        "en": "I am EvidenceRAG. I answer questions from your documents, show the source of each"
        " answer, and tell you when the documents do not contain it. What would you like to know?",
        "bn": "আমি EvidenceRAG। আমি আপনার নথি থেকে প্রশ্নের উত্তর দিই, প্রতিটি উত্তরের উৎস দেখাই,"
        " আর নথিতে উত্তর না থাকলে তা জানিয়ে দিই। আপনি কী জানতে চান?",
    },
}


def _segment(words: list[str]) -> list[tuple[Kind | None, ReplyLanguage]] | None:
    """Split ``words`` into listed phrases, starting with a phrase (not an extra word), longest
    first. None when the whole message cannot be covered."""
    n = len(words)
    best: list[list[tuple[Kind | None, ReplyLanguage]] | None] = [None] * n + [[]]
    for i in range(n - 1, -1, -1):
        for size in range(min(_LONGEST, n - i), 0, -1):
            entry = _TABLE.get(tuple(words[i : i + size]))
            rest = best[i + size]
            if entry is None or rest is None or (i == 0 and entry[0] is None):
                continue
            best[i] = [entry, *rest]
            break
    return best[0] if words else None


def match_small_talk(text: str) -> SmallTalk | None:
    """The fixed reply for a message that consists only of small talk, else None.

    Sees only this message, never history. Identity wins over thanks, thanks over greeting; the
    reply is Bangla if any matched phrase or extra word is Bangla (either script), else English.
    """
    normalised = _normalise(text)
    if len(normalised) > MAX_CHARS:
        return None
    parts = _segment(normalised.split())
    if parts is None:
        return None
    kinds = {kind for kind, _ in parts}
    kind: Kind = (
        "identity" if "identity" in kinds else "thanks" if "thanks" in kinds else "greeting"
    )
    language: ReplyLanguage = "bn" if any(lang == "bn" for _, lang in parts) else "en"
    return SmallTalk(kind=kind, language=language, reply=_REPLIES[kind][language])
