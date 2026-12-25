"""Sentence windows and their ranking (ADR-0052). Expected values are hand-worked."""

import pytest

from evidencerag.core.passage_windows import passage_windows, rank_windows

FIVE = "A one. B two. C three. D four. E five."


def test_windows_of_three_every_two_sentences() -> None:
    # sentences 1-3, then 3-5; the second reaches the end
    assert passage_windows(FIVE) == ["A one. B two. C three.", "C three. D four. E five."]


def test_short_passage_has_no_window_besides_itself() -> None:
    assert passage_windows("") == []
    assert passage_windows("  \n ") == []
    assert passage_windows("One. Two. Three.") == []  # the whole passage is scored by the caller


def test_markdown_lines_and_danda_are_sentences() -> None:
    text = "## ছুটি\n\nবছরে ২২ দিন। আবেদন আগে।\n- Badges\n- Drills"
    assert passage_windows(text, size=2, stride=2) == [
        "## ছুটি\n\nবছরে ২২ দিন।",
        "আবেদন আগে।\n- Badges",
        "- Drills",
    ]


def test_very_long_sentence_is_cut_at_whitespace_or_hard() -> None:
    assert passage_windows("aaa bbb ccc", size=1, stride=1, max_unit_chars=7) == ["aaa bbb", "ccc"]
    assert passage_windows("abcdefgh", size=1, stride=1, max_unit_chars=3) == ["abc", "def", "gh"]


@pytest.mark.parametrize(("size", "stride"), [(1, 1), (2, 1), (3, 2), (5, 3)])
def test_windows_cover_all_text_and_stay_bounded(size: int, stride: int) -> None:
    head = "# Head\n\n" + " ".join(f"Item {i} is here." for i in range(23))
    text = head + "\n|a|b|\n" + "".join(f"{i:03}" for i in range(30))
    windows = passage_windows(text, size=size, stride=stride, max_unit_chars=40)
    covered: set[int] = set()  # every window is unique in the text, so index finds it
    for w in windows:
        at = text.index(w)
        covered.update(range(at, at + len(w)))
    assert all(ch.isspace() or i in covered for i, ch in enumerate(text))
    # units: 1 heading + 23 sentences + 1 table row + 3 pieces of the 90 digits = 28
    assert len(windows) <= 28 // stride + 1


def test_bad_arguments_are_rejected() -> None:
    with pytest.raises(ValueError, match="stride"):
        passage_windows(FIVE, size=2, stride=3)


def test_rank_windows_by_shared_words_ties_in_order() -> None:
    windows = ["Visitors sign in.", "বছরে ২২ দিন ছুটি।", "Leave is paid.", "২২ দিন।"]
    # claim words {বছরে, ২২, দিন}: window 1 shares 3, window 3 shares 2, windows 0 and 2 none
    assert rank_windows("বছরে ২২ দিন।", windows) == [1, 3, 0, 2]
