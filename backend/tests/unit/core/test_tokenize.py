import pytest

from evidencerag.core.lexical.tokenize import ENGLISH_STOPWORDS, TOKENIZER_VERSION, tokenize


def test_version_and_stoplist_size() -> None:
    assert TOKENIZER_VERSION == 2
    assert len(ENGLISH_STOPWORDS) == 33


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("", []),
        ("   ...  ", []),
        ("Max_Length", ["max", "length"]),  # casefold, underscore splits
        ("path-param.name", ["path", "param", "name"]),
        ("Straße", ["strasse"]),  # casefold, not lower
        ("ＦＡＳＴ ｑ１", ["fast", "q1"]),  # NFKC folds full-width letters and digits
        ("v2 ٣ items", ["v2", "٣", "items"]),  # unicode digits are tokens
        ("a a b", ["a", "a", "b"]),  # duplicates kept
    ],
)
def test_tokenize(text: str, want: list[str]) -> None:
    assert tokenize(text) == want


def test_stopwords_on_and_off() -> None:
    text = "The path is not in the URL"
    assert tokenize(text) == ["the", "path", "is", "not", "in", "the", "url"]
    assert tokenize(text, stopwords="english") == ["path", "url"]  # "not" is on the list


def test_unknown_stopwords_option_raises() -> None:
    with pytest.raises(ValueError):
        tokenize("x", stopwords="french")  # type: ignore[arg-type]


def test_bangla_words_stay_whole() -> None:
    assert tokenize("বাংলাদেশের রাজধানী ঢাকা।") == ["বাংলাদেশের", "রাজধানী", "ঢাকা"]
    assert tokenize("ঢাকা।।ঢাকা॥") == ["ঢাকা", "ঢাকা"]  # danda and double danda split
    assert tokenize("১২৩ টাকা") == ["১২৩", "টাকা"]  # Bengali digits are tokens


def test_marks_and_joiners_stay_inside_tokens() -> None:
    assert tokenize("ক্\u200cষ") == ["ক্\u200cষ"]  # virama + ZWNJ
    assert tokenize("র\u200d্য") == ["র\u200d্য"]  # ZWJ
    assert tokenize("e\u0301cole") == ["\u00e9cole"]  # NFC composes first


def test_stray_marks_and_joiners_are_not_tokens() -> None:
    assert tokenize("\u09be \u200d \u200c") == []
    assert tokenize("a \u09be b") == ["a", "b"]


def test_bangla_with_stopwords_option() -> None:
    assert tokenize("the ঢাকা is", stopwords="english") == ["ঢাকা"]


def test_ascii_output_identical_to_v1_regex() -> None:
    import random
    import re

    old = re.compile(r"[^\W_]+")
    rng = random.Random(0)
    alphabet = [chr(c) for c in range(32, 127)] + ["\n", "\t"]
    for _ in range(3000):
        s = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        assert tokenize(s) == old.findall(s.casefold()), s
