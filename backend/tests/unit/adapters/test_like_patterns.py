"""Search terms become literal, normalised LIKE patterns (ADR-0049 §6, §7)."""

from evidencerag.adapters.storage.conversations import like_patterns


def test_specials_are_escaped_and_terms_wrapped() -> None:
    assert like_patterns(["100%", "a_b", "c\\d"]) == ["%100\\%%", "%a\\_b%", "%c\\\\d%"]


def test_lower_case_nfc_and_zero_width_removed() -> None:
    assert like_patterns(["HeLLo"]) == ["%hello%"]
    assert like_patterns(["র\u200d\u200cয"]) == ["%রয%"]
    assert like_patterns(["\u09df"]) == ["%\u09af\u09bc%"]  # precomposed YYA decomposes
    assert like_patterns([]) == []
