import pytest

from evidencerag.core.lexical.tokenize import ENGLISH_STOPWORDS, TOKENIZER_VERSION, tokenize


def test_version_and_stoplist_size() -> None:
    assert TOKENIZER_VERSION == 1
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
