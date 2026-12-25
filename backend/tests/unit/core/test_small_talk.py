"""Whole-message small talk (ADR-0050): what matches, its language, and what must not match."""

import unicodedata

import pytest

from evidencerag.core.small_talk import MAX_CHARS, match_small_talk
from evidencerag.domain.answer import is_abstention

EN_GREETINGS = [
    "hi", "hello", "hey", "greetings", "good morning", "good afternoon", "good evening",
    "how are you", "how are you doing", "how is it going", "what's up",
]  # fmt: skip
BN_GREETINGS = [
    "হাই", "হ্যালো", "সালাম", "আসসালামু আলাইকুম", "নমস্কার", "আদাব", "শুভ সকাল", "শুভ সন্ধ্যা",
    "কেমন আছ", "কেমন আছো?", "কেমন আছেন", "কী খবর", "কি খবর", "salam", "assalamu alaikum",
    "Assalamualaikum", "nomoskar", "adab", "shuvo sokal", "kemon acho", "kemon aso",
    "kemon achen", "kemon asen", "ki khobor",
]  # fmt: skip
EN_THANKS = ["thanks", "thank you", "thank you so much", "thank you very much", "thanks a lot",
             "many thanks", "thx"]  # fmt: skip
BN_THANKS = ["ধন্যবাদ", "অনেক ধন্যবাদ", "dhonnobad", "onek dhonnobad"]
EN_IDENTITY = [
    "who are you", "what are you", "what is your name", "what's your name", "your name",
    "what can you do", "what do you do", "help", "can you tell me your name?",
    "Could you tell me what your name is", "please tell me who you are", "tell me your name",
    "may I know your name", "can I know what you can do", "can you tell me what you do",
]  # fmt: skip
BN_IDENTITY = [
    "তুমি কে", "আপনি কে?", "তোমার নাম কি", "তোমার নাম কী?", "আপনার নাম কি", "তোমার নাম বলো",
    "আপনার নাম বলুন", "তুমি কী করতে পারো", "তুমি কি করতে পারো", "আপনি কি করতে পারেন",
    "tumi ke", "apni ke", "tomar nam ki", "apnar nam ki", "tomar nam bolo", "apnar nam bolun",
    "tumi ki korte paro", "apni ki korte paren",
]  # fmt: skip


@pytest.mark.parametrize(
    ("kind", "language", "text"),
    [
        (kind, language, text)
        for kind, language, texts in (
            ("greeting", "en", EN_GREETINGS),
            ("greeting", "bn", BN_GREETINGS),
            ("thanks", "en", EN_THANKS),
            ("thanks", "bn", BN_THANKS),
            ("identity", "en", EN_IDENTITY),
            ("identity", "bn", BN_IDENTITY),
        )
        for text in texts
    ],
)
def test_listed_phrases(kind: str, language: str, text: str) -> None:
    got = match_small_talk(text)
    assert got is not None
    assert (got.kind, got.language) == (kind, language)
    assert not is_abstention(got.reply)


@pytest.mark.parametrize(
    ("text", "kind", "language"),
    [
        ("  HI!!!  ", "greeting", "en"),
        ("hiii", "greeting", "en"),
        ("Hellooo 👋🏽", "greeting", "en"),
        ("hey there, everyone ❤️", "greeting", "en"),
        ("hi, how are you?", "greeting", "en"),
        ("hi, can you tell me your name please", "identity", "en"),
        ("thanks, bye".removesuffix(", bye") + " bro", "thanks", "en"),
        ("hello, thank you", "thanks", "en"),
        ("thank you, who are you?", "identity", "en"),
        ("hi ভাই", "greeting", "bn"),
        ("hello vai", "greeting", "bn"),
        ("হ্যালো\u200c!", "greeting", "bn"),
        ("ধন্যবাদ ভাইয়া।", "thanks", "bn"),
    ],
)
def test_noise_extra_words_and_mixed_kinds(text: str, kind: str, language: str) -> None:
    got = match_small_talk(text)
    assert got is not None
    assert (got.kind, got.language) == (kind, language)


@pytest.mark.parametrize(
    ("kind", "language", "text"),
    [
        ("greeting", "bn", "আপনি কেমন আছেন"),
        ("greeting", "bn", "তুমি কেমন আছো?"),
        ("greeting", "bn", "কেমন আছেন আপনি"),
        ("greeting", "bn", "আপনি ভালো আছেন?"),
        ("greeting", "bn", "tumi kemon acho"),
        ("greeting", "bn", "apni kmn asen?"),
        ("greeting", "bn", "kemon acho tumi"),
        ("greeting", "bn", "হাইইই"),
        ("greeting", "en", "hii"),
        ("greeting", "en", "heyy there"),
        ("greeting", "en", "helllo"),
        ("greeting", "en", "goood morninggg"),
        ("greeting", "en", "how's it going?"),
        ("greeting", "en", "hello, how are you today?"),
        ("thanks", "en", "thank u"),
        ("thanks", "en", "ok thanks"),
        ("thanks", "bn", "আচ্ছা ধন্যবাদ"),
        ("identity", "en", "who r u"),
        ("identity", "en", "can you please tell me your name"),
        ("identity", "bn", "তুমি কি করতে পার"),
        ("identity", "bn", "কে তুমি?"),
        ("identity", "bn", "tomar name ki"),
        ("identity", "en", "help!"),
    ],
)
def test_common_spellings_and_pronoun_forms(kind: str, language: str, text: str) -> None:
    got = match_small_talk(text)
    assert got is not None
    assert (got.kind, got.language) == (kind, language)


@pytest.mark.parametrize(
    "text",
    [
        "help()",
        "help(len)",
        "--help",
        "-help",
        "`help`",
        "__help__",
        "what is --help?",
        "helo",  # a letter fewer than listed is not a stretched spelling
        "god morning",
        "ok",
        "আপনি কেমন আছেন সেটা নথিতে কী বলা আছে?",
        "tumi kemon acho bolte paro path parameter ki",
        "how are you today supposed to configure it?",
        "who r u required to notify?",
    ],
)
def test_code_and_near_misses_do_not_match(text: str) -> None:
    assert match_small_talk(text) is None


def test_precomposed_and_decomposed_yya_match() -> None:
    precomposed, decomposed = "হাই ভাই\u09dfা", "হাই ভাই\u09af\u09bcা"
    assert precomposed != decomposed
    assert unicodedata.normalize("NFC", precomposed) == decomposed
    assert match_small_talk(precomposed) == match_small_talk(decomposed) is not None


@pytest.mark.parametrize(
    "text",
    [
        "hi, which river flows through Sylhet?",
        "who was Salam?",
        "thanks to whom was it built?",
        "what is your name policy for path parameters?",
        "can you tell me your name for the river in Sylhet?",
        "who are you required to notify?",
        "what can you do with path parameters?",
        "আপনি কে ছিলেন ভাষা আন্দোলনে?",
        "তোমার নাম কি নদীর নাম?",
        "can you tell me",
        "please",
        "How does this work?",
        "how do I use this",
        "tell me how to use this",
        "ভাই",
        "?",
        "👋",
        "",
        "hi " * 40,
    ],
)
def test_questions_and_noise_do_not_match(text: str) -> None:
    assert match_small_talk(text) is None


def test_length_limit_is_on_the_normalised_text() -> None:
    assert match_small_talk("hi" + "!" * 500) is not None
    assert match_small_talk("h" + "i" * 500) is not None
    assert len("hi " * 27) - 1 == MAX_CHARS  # "hi" 27 times is exactly 80 characters
    assert match_small_talk("hi " * 27) is not None
    assert match_small_talk("hi " * 28) is None


def test_reply_texts_are_in_the_reply_language() -> None:
    en, bn = match_small_talk("who are you"), match_small_talk("আপনি কে")
    assert en is not None and bn is not None
    assert en.reply.startswith("I am EvidenceRAG.")
    assert bn.reply.startswith("আমি EvidenceRAG।")
