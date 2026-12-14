import pytest

from evidencerag.core.language import text_language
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
        # Mixed: letters আ ম (ি is a mark, not a letter) + A P I k e y + চ ই (া is a mark)
        # = 4 Bengali, 6 Latin of 10 -> en
        ("আমি API key চাই", "en"),
        ("Reset করুন password now please", "en"),
        ("ab কখ", "other"),  # 2 en vs 2 bn: exact half is not a majority
        ("abc কখ", "en"),  # 3 of 5
        ("2024 সালের রিপোর্ট", "bn"),  # digits ignored
        ("ab कख", "other"),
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
