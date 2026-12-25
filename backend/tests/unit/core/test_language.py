import json
from pathlib import Path

import pytest

from evidencerag.core.language import evidence_language, has_bengali, is_banglish, text_language
from evidencerag.domain.answer import ABSTAIN_PHRASE, ABSTAIN_PHRASES, is_abstention


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("How do I reset my password?", "en"),
        ("Café résumé naïve", "en"),
        ("পাসওয়ার্ড কীভাবে রিসেট করব?", "bn"),
        ("", "other"),
        ("   \n", "other"),
        ("12345 6789", "other"),
        ("?!... --", "other"),
        ("पासवर्ड कैसे बदलें", "other"),  # Devanagari
        ("пароль", "other"),
        # Mixed: letters আ ম + A P I k e y + চ ই = 4 Bengali of 10 = 40% >= 30% -> bn
        ("আমি API key চাই", "bn"),
        ("Reset করুন password now please", "en"),  # 5 Bengali of 26 letters < 30%
        ("ab কখ", "bn"),  # 2 of 4
        ("abcd কখ", "bn"),  # 2 of 6 = 33%
        ("abcdefg কখ", "en"),  # 2 of 9 = 22%, Latin majority
        ("2024 সালের রিপোর্ট", "bn"),  # digits ignored
        ("ab कख", "other"),  # 2 Latin of 4, not a majority
    ],
)
def test_text_language(text: str, want: str) -> None:
    assert text_language(text) == want


def test_abstain_phrases() -> None:
    assert ABSTAIN_PHRASES["en"] == ABSTAIN_PHRASE
    assert ABSTAIN_PHRASES["bn"] == "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।"
    assert text_language(ABSTAIN_PHRASES["bn"]) == "bn"
    assert text_language(ABSTAIN_PHRASES["en"]) == "en"


@pytest.mark.parametrize("lang", ["en", "bn"])
def test_is_abstention_exact_and_normalised(lang: str) -> None:
    p = ABSTAIN_PHRASES[lang]
    assert is_abstention(p)
    assert is_abstention(f"  {p}\n")
    assert is_abstention(p.replace(" ", "  \t"))
    assert not is_abstention(f"{p} Also this.")
    assert not is_abstention(f"Note. {p}")
    assert not is_abstention("")


def test_is_abstention_nfc() -> None:
    import unicodedata

    p = ABSTAIN_PHRASES["bn"]
    assert is_abstention(unicodedata.normalize("NFD", p))


def test_has_bengali() -> None:
    assert has_bengali("The Padma Bridge (পদ্মা সেতু) opened in 2022.")
    assert not has_bengali("The Padma Bridge")
    assert not has_bengali("")
    assert not has_bengali("12 | 34 | 56")  # letterless table
    assert not has_bengali("\u09be")  # a lone vowel sign is a mark, not a letter


EN = ABSTAIN_PHRASES["en"]
BN = ABSTAIN_PHRASES["bn"]
# Same table lives in web/lib/chat-model.test.ts
ABSTAIN_CASES = [
    (EN, True),
    (f'"{EN}"', True),
    (EN.rstrip("."), True),
    (EN.lower(), True),
    (f"{EN} [c1]", True),
    (f"{EN}[c1][c2]", True),
    (f"\u201c{BN}\u201d", True),
    (f"\u00ab{BN}\u00bb", True),
    (f"'{EN}'", True),
    (BN.rstrip("\u0964"), True),
    (f"{BN} [c1]", True),
    (f"{EN} Also this.", False),
    (f"Note. {BN}", False),
    (f"{EN} {BN}", False),
    ("", False),
]


@pytest.mark.parametrize(("text", "want"), ABSTAIN_CASES)
def test_is_abstention_table(text: str, want: bool) -> None:
    assert is_abstention(text) is want


@pytest.mark.parametrize(
    ("quotes", "want"),
    [
        (["net income grew"], "en"),
        (["নিট আয়"], "bn"),
        # joined text: 21 Latin letters vs 2 Bengali (য়) letters; Bengali share < 30% -> en
        (["net income grew by twelve", "আয়"], "en"),
        (["net", "নিট আয় বেড়েছে"], "bn"),  # 3 Latin vs 11 Bengali letters
        (["2024", "15"], "other"),
        ([], None),
    ],
)
def test_evidence_language(quotes: list[str], want: str | None) -> None:
    assert evidence_language(quotes) == want


def test_document_dominant_language_rule() -> None:
    bn = "কখগঘঙ"  # 5 Bengali letters
    # 10% Bangla: 5 / (5 + 45) -> en
    assert text_language(bn + " " + "a" * 45) == "en"
    # 40% Bangla: 5 / (5 + 8) = 38.5% >= 30% -> bn
    assert text_language(bn + " " + "a" * 8) == "bn"


def test_is_banglish() -> None:
    for text in (
        "kevin ke koto mash er jail dise",
        "ei boi ta ki niye",
        "boi er lekhok ke",
        "ami bangla te jante chai kevin koto din jail e chilo",
    ):
        assert is_banglish(text), text
    for text in (
        "what is the key to a door",
        "who is Ken",
        "What is the ER ETA?",
        "who is Den Kar",
        "ke",
        "",
        "কেভিন কে",
    ):
        assert not is_banglish(text), text


def test_no_evaluation_question_is_taken_for_banglish() -> None:
    golden = Path(__file__).resolve().parents[4] / "golden"
    rows = [line for f in golden.glob("*/v*.jsonl") for line in f.read_text().splitlines() if line]
    assert len(rows) > 100
    assert not [q for r in rows if is_banglish(q := json.loads(r)["question"])]
