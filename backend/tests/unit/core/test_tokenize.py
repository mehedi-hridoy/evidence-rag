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


def _old_loop_tokenize(text: str) -> list[str]:
    """The v2 per-character loop (pre-#134), kept as the reference for the regex."""
    import re
    import unicodedata

    alnum = re.compile(r"[^\W_]")
    joiners = frozenset("\u200c\u200d")

    def inside(ch: str) -> bool:
        return alnum.match(ch) is not None or ch in joiners or unicodedata.category(ch)[0] == "M"

    s = unicodedata.normalize("NFKC", text).casefold()
    tokens: list[str] = []
    n = len(s)
    i = 0
    while i < n:
        if alnum.match(s[i]) is None:
            i += 1
            continue
        j = i + 1
        while j < n and inside(s[j]):
            j += 1
        tokens.append(s[i:j])
        i = j
    return tokens


def test_regex_identical_to_v2_loop_on_20k_random_strings() -> None:
    import random

    rng = random.Random(134)
    pools = [
        [chr(c) for c in range(32, 127)],  # ASCII incl. "_" and punctuation
        [chr(c) for c in range(0x0980, 0x09FF)],  # Bengali, signs and virama included
        [chr(c) for c in range(0x0900, 0x097F)],  # Devanagari
        [chr(c) for c in range(0x0300, 0x0370)],  # combining accents
        ["\u200c", "\u200d", "\u0964", "\u0965", "_", " ", "\n", "-", ".", "é", "ß", "ﬁ"],
    ]
    for _ in range(20_000):
        s = "".join(rng.choice(rng.choice(pools)) for _ in range(rng.randint(0, 30)))
        assert tokenize(s) == _old_loop_tokenize(s), repr(s)


@pytest.mark.parametrize(
    ("precomposed", "decomposed"),
    [("ড়", "ড়"), ("ঢ়", "ঢ়"), ("য়", "য়")],
)
def test_nukta_letters_precomposed_and_decomposed_tokenize_the_same(
    precomposed: str, decomposed: str
) -> None:
    for pre, dec in ((f"আ{precomposed}ি", f"আ{decomposed}ি"), (precomposed, decomposed)):
        assert tokenize(pre) == tokenize(dec)
        assert len(tokenize(dec)) == 1  # the nukta does not split the word
