"""Project helpers the bake-off needs, with fallbacks for code still in open PRs.

PR #150 (language detection, Bangla abstain phrase, language-aware prompt) is not on ``dev`` yet.
Until it merges, the harness uses local mirrors of its ``text_language``, ``is_abstention`` and
``SYSTEM_PROMPT`` so the prompt is the one chat will use. ``PROMPT_SOURCE`` records which path ran
and goes into every result row. After #150 merges the imports win and the mirrors are dead code.
"""

import re
import unicodedata

from evidencerag.core.llm import Message

try:
    from evidencerag.core.language import text_language
    from evidencerag.domain.answer import ABSTAIN_PHRASES, is_abstention

    PROMPT_SOURCE = "project"
except ImportError:  # PR #150 not merged
    PROMPT_SOURCE = "mirror-of-pr-150"
    ABSTAIN_PHRASES = {
        "en": "I could not find this in your documents.",
        "bn": "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।",
    }
    _MARKER = re.compile(r"\s*\[c\d+\]")
    _QUOTES = "\"'“”‘’«»"

    def _norm(text: str) -> str:
        t = unicodedata.normalize("NFC", _MARKER.sub("", text)).casefold()
        t = " ".join(t.split()).strip(_QUOTES + " ")
        return t.rstrip(".।").rstrip().strip(_QUOTES + " ")

    _PHRASES = frozenset(_norm(p) for p in ABSTAIN_PHRASES.values())

    def is_abstention(text: str) -> bool:
        return _norm(text) in _PHRASES

    def text_language(text: str) -> str:  # type: ignore[misc,unused-ignore]
        letters = bn = latin = 0
        for ch in text:
            if not ch.isalpha():
                continue
            letters += 1
            if "ঀ" <= ch <= "৿":
                bn += 1
            elif ch.isascii() or 0xC0 <= ord(ch) <= 0x24F:
                latin += 1
        if letters == 0:
            return "other"
        if bn / letters >= 0.3:
            return "bn"
        return "en" if latin / letters > 0.5 else "other"


MIRROR_SYSTEM_PROMPT = (
    "You answer questions using only the numbered context blocks provided by the user. "
    "After every sentence that relies on a block, cite it with its label in square brackets, "
    "for example [c1], placed after the sentence's final punctuation. "
    "Do not use knowledge from outside the context. "
    "Answer in the language of the question. "
    "If the context does not contain the answer, reply with exactly this phrase and nothing "
    f'else: "{ABSTAIN_PHRASES["en"]}" when the question is in English, '
    f'"{ABSTAIN_PHRASES["bn"]}" when the question is in Bangla.'
)


def fix_system_prompt(messages: tuple[Message, ...]) -> tuple[Message, ...]:
    """Swap in the mirrored system prompt while the project's is not language-aware yet."""
    if PROMPT_SOURCE == "project":
        return messages
    return (Message(role="system", content=MIRROR_SYSTEM_PROMPT), *messages[1:])


def single_phrase_prompt(question: str) -> str:
    """Experiment (#137): name only the abstain phrase for the question's language."""
    phrase = ABSTAIN_PHRASES["bn"] if text_language(question) == "bn" else ABSTAIN_PHRASES["en"]
    return (
        "You answer questions using only the numbered context blocks provided by the user. "
        "After every sentence that relies on a block, cite it with its label in square brackets, "
        "for example [c1], placed after the sentence's final punctuation. "
        "Do not use knowledge from outside the context. "
        "Answer in the language of the question. "
        "If the context does not contain the answer, your whole reply must be exactly: "
        f'"{phrase}" Do not explain, apologise or add any other sentence.'
    )


def apply_prompt_variant(messages: tuple[Message, ...], variant: str) -> tuple[Message, ...]:
    if variant != "single-phrase":
        return messages
    question = messages[-1].content.rsplit("Question: ", 1)[-1]
    return (Message(role="system", content=single_phrase_prompt(question)), *messages[1:])
