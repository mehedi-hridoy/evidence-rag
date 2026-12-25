"""Whole-message small talk and its fixed replies (ADR-0050). Pure. Agent-written core (waiver).

Only the chat service uses this: the engine and the evaluation executor never import it.
"""

import re
import unicodedata
from dataclasses import dataclass
from itertools import groupby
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
# Marks of code or a command line: `help`, help(), --help, __help__. Punctuation is otherwise
# dropped, so this is checked on the raw message.
_CODE = re.compile(r"(?<![^\W\d_])`|`(?![^\W\d_])|\w\(|(?<!\S)-{1,2}(?=\w)|_")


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
    return " ".join(text.split())


def _forms(*groups: str) -> list[str]:
    """Every combination of one ``|``-separated choice from each group, joined by spaces."""
    out = [""]
    for group in groups:
        out = [f"{head} {choice}".strip() for head in out for choice in group.split("|")]
    return out


_LEAD_INS = (
    "can you tell me|can you please tell me|can u tell me|could you tell me"
    "|could you please tell me|please tell me|pls tell me|plz tell me|tell me|may i know|can i know"
)
_INDIRECT = (
    "your name|ur name|what your name is|what is your name|who you are|who are you|who are u"
    "|who r u|what you can do|what can you do|what can u do|what you do"
    "|about yourself|about you|about urself|something about yourself|how to use this|how to use you"
)

# (kind, reply language, phrases). Kind None: an extra word, allowed only after a phrase.
_PHRASES: tuple[tuple[Kind | None, ReplyLanguage, list[str]], ...] = (
    (
        "greeting",
        "en",
        [
            *_forms("hi|hello|hey|greetings|good morning|good afternoon|good evening|whats up"),
            *_forms(
                "how are you|how are u|how r u|how r you|how are you doing|how are u doing"
                "|how is it going|hows it going",
                "|today",
            ),
        ],
    ),
    (
        "greeting",
        "bn",
        [
            *_forms("হাই|হ্যালো|সালাম|আসসালামু আলাইকুম|নমস্কার|আদাব|শুভ সকাল|শুভ সন্ধ্যা"),
            # "How are you", the pronoun optional and on either side.
            *_forms("|তুমি|আপনি|তুই", "কেমন", "আছ|আছো|আছেন|আছিস"),
            *_forms("কেমন", "আছ|আছো|আছেন|আছিস", "তুমি|আপনি|তুই"),
            *_forms("|তুমি|আপনি", "ভালো|ভাল", "আছ|আছো|আছেন"),
            *_forms("|তোমার|আপনার", "কী|কি", "খবর"),
            *_forms("salam|assalamu|assalamu alaikum|assalamualaikum|nomoskar|adab|shuvo sokal"),
            *_forms(
                "|tumi|apni|tui",
                "kemon|kmon|kmn",
                "acho|aco|aso|achen|asen|achis|achish|asos",
            ),
            *_forms("kemon|kmon|kmn", "acho|aco|aso|achen|asen|achis|achish|asos", "tumi|apni|tui"),
            *_forms("|tumi|apni", "bhalo|valo", "acho|achen|aso|asen"),
            *_forms("|tomar|apnar", "ki", "khobor|khobr"),
        ],
    ),
    (
        "thanks",
        "en",
        [
            *_forms(
                "thanks|thank you|thank u|thankyou|thank you so much|thank u so much"
                "|thank you very much|thanks a lot|many thanks|thx|thanx|tnx"
            ),
            *_forms("ok|okay|alright", "thanks|thank you|thank u|thx"),
        ],
    ),
    (
        "thanks",
        "bn",
        [
            *_forms("ধন্যবাদ|অনেক ধন্যবাদ|dhonnobad|onek dhonnobad|donnobad|dhonyobad"),
            *_forms("ঠিক আছে|আচ্ছা", "ধন্যবাদ"),
            *_forms("ok|okay|thik ache|accha", "dhonnobad"),
        ],
    ),
    (
        "identity",
        "en",
        [
            *_forms(
                "who are you|who are u|who r u|who r you|what are you|what are u|what r u"
                "|what is your name|whats your name|your name|what is ur name|whats ur name|ur name"
                "|what can you do|what can u do|what do you do|what do u do|help"
                "|introduce yourself|about yourself|about you|how to use this|how do i use this"
                "|how does this work|how do you work|what is this app"
            ),
            *_forms(_LEAD_INS, _INDIRECT),
        ],
    ),
    (
        "identity",
        "bn",
        [
            *_forms("তুমি|আপনি|তুই", "কে"),
            *_forms("কে", "তুমি|আপনি|তুই"),
            *_forms("তোমার|আপনার", "নাম", "কী|কি|বলো|বলুন"),
            *_forms("তুমি", "কী|কি", "করতে পারো|করতে পার"),
            *_forms("আপনি", "কী|কি", "করতে পারেন"),
            *_forms("tumi ke|apni ke|ke tumi|ke apni|tomar nam bolo|apnar nam bolun"),
            *_forms("tomar|tomr|apnar", "nam|name", "ki"),
            *_forms("tumi ki korte", "paro|par"),
            *_forms("apni ki korte paren"),
        ],
    ),
    (None, "en", _forms("there|everyone|all|bro|sir|please|pls|plz")),
    (None, "bn", _forms("ভাই|ভাইয়া|আপু|বলো|বলুন|vai|bhai|vaiya|bhaiya|apu|bolo|bolun")),
)

# Keys pass through the same normaliser as messages (NFC splits the precomposed য়).
_TABLE: dict[tuple[str, ...], tuple[Kind | None, ReplyLanguage]] = {
    tuple(_normalise(phrase).split()): (kind, language)
    for kind, language, phrases in _PHRASES
    for phrase in phrases
}
_LONGEST = max(len(words) for words in _TABLE)


def _runs(word: str) -> list[int]:
    return [len(list(group)) for _, group in groupby(word)]


def _squeeze(word: str) -> str:
    return "".join(ch for ch, _ in groupby(word))


# Listed words by their squeezed form, longest first.
_SPELLINGS: dict[str, list[str]] = {}
for _word in sorted({w for words in _TABLE for w in words}, key=lambda w: (-len(w), w)):
    _SPELLINGS.setdefault(_squeeze(_word), []).append(_word)


def _respell(word: str) -> str:
    """Undo stretched letters ("helllo", "hii"): the listed word that has the same letters and no
    more of any of them than ``word``. Unknown words are returned as they are."""
    for known in _SPELLINGS.get(_squeeze(word), ()):
        if all(typed >= listed for typed, listed in zip(_runs(word), _runs(known), strict=True)):
            return known
    return word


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
        "en": "I am EvidenceRAG. Add a PDF, Markdown or text file and ask about it. I answer only"
        " from your documents, show where each answer was found, and tell you when it is not there."
        " Try \u201cSummarise this document\u201d, or ask for one fact in it.",
        "bn": "আমি EvidenceRAG। একটি PDF, Markdown বা টেক্সট ফাইল যোগ করে প্রশ্ন করুন। আমি শুধু আপনার"
        " নথি থেকে উত্তর দিই, প্রতিটি উত্তরের উৎস দেখাই, আর উত্তর না থাকলে তা জানিয়ে দিই।"
        " শুরু করতে লিখুন: \u201cএই নথির সারাংশ দাও\u201d।",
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
    if _CODE.search(text):
        return None
    normalised = " ".join(_respell(word) for word in _normalise(text).split())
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
