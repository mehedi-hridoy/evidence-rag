"""Sentence windows and their ranking (ADR-0052, ADR-0055). Expected values are hand-worked."""

import pytest

from evidencerag.core.passage_windows import (
    join_wrapped_lines,
    passage_windows,
    rank_windows,
)

FIVE = "A one. B two. C three. D four. E five."


def test_windows_of_three_every_two_sentences() -> None:
    # sentences 1-3, then 3-5; the second reaches the end
    assert passage_windows(FIVE) == ["A one. B two. C three.", "C three. D four. E five."]


def test_short_passage_has_no_window_besides_itself() -> None:
    assert passage_windows("") == []
    assert passage_windows("  \n ") == []
    assert passage_windows("One. Two. Three.") == []  # the whole passage is scored by the caller


def test_markdown_lines_and_danda_are_sentences() -> None:
    text = "বছরে ২২ দিন। আবেদন আগে।\n- Badges\n- Drills\n|a|b|"
    assert passage_windows(text, size=2, stride=2) == [
        "বছরে ২২ দিন। আবেদন আগে।",
        "- Badges\n- Drills",
        "|a|b|",
    ]


def test_headings_are_left_out_and_never_spanned() -> None:
    text = "# Policy\n\n## Leave\nA one. B two.\n\n### Remote ###\nC three.\n## End"
    assert passage_windows(text) == ["A one. B two.", "C three."]


def test_a_heading_over_one_short_section_still_gives_a_window() -> None:
    assert passage_windows("## Leave\nA one.") == ["A one."]
    assert passage_windows("# Only\n## Headings") == []


@pytest.mark.parametrize(
    "heading", ["## 2. Leave", "## What is covered? Read on", "## ১। ছুটি", "   # Leave", "#"]
)
def test_the_whole_heading_line_is_left_out(heading: str) -> None:
    assert passage_windows(f"Intro.\n{heading}\nA one. B two.") == ["Intro.", "A one. B two."]


def test_a_hash_inside_a_line_or_indented_as_code_is_not_a_heading() -> None:
    text = "See the issue. # 5 is open.\n    # code"
    assert passage_windows(text, size=1, stride=1) == ["See the issue.", "# 5 is open.", "# code"]


def test_hash_signs_that_are_not_headings_stay() -> None:
    text = "#tag one. Issue # 5 is open.\n####### seven"
    assert passage_windows(text, size=1, stride=1) == [
        "#tag one.",
        "Issue # 5 is open.",
        "####### seven",
    ]


def test_very_long_sentence_is_cut_at_whitespace_or_hard() -> None:
    assert passage_windows("aaa bbb ccc", size=1, stride=1, max_unit_chars=7) == ["aaa bbb", "ccc"]
    assert passage_windows("abcdefgh", size=1, stride=1, max_unit_chars=3) == ["abc", "def", "gh"]


@pytest.mark.parametrize(("size", "stride"), [(1, 1), (2, 1), (3, 2), (5, 3)])
def test_windows_cover_all_text_but_headings_and_stay_bounded(size: int, stride: int) -> None:
    head = "# Head\n\n" + " ".join(f"Item {i} is here." for i in range(23))
    text = head + "\n|a|b|\n" + "".join(f"{i:03}" for i in range(30))
    windows = passage_windows(text, size=size, stride=stride, max_unit_chars=40)
    covered: set[int] = set()  # every window is unique in the text, so index finds it
    for w in windows:
        at = text.index(w)
        covered.update(range(at, at + len(w)))
    body = len("# Head")
    assert all(ch.isspace() or i in covered for i, ch in enumerate(text) if i >= body)
    assert not covered & set(range(body))
    # units: 23 sentences + 1 table row + 3 pieces of the 90 digits = 27
    assert len(windows) <= 27 // stride + 1


def test_bad_arguments_are_rejected() -> None:
    with pytest.raises(ValueError, match="stride"):
        passage_windows(FIVE, size=2, stride=3)


def test_rank_windows_by_shared_words_ties_in_order() -> None:
    windows = ["Visitors sign in.", "বছরে ২২ দিন ছুটি।", "Leave is paid.", "২২ দিন।"]
    # claim words {বছরে, ২২, দিন}: window 1 shares 3, window 3 shares 2, windows 0 and 2 none
    assert rank_windows("বছরে ২২ দিন।", windows) == [1, 3, 0, 2]


def test_rank_windows_matches_digits_across_scripts() -> None:
    windows = ["Lock laptops.", "Report within 2 hours.", "Allow 23 days."]
    assert rank_windows("২ ঘণ্টার মধ্যে", windows) == [1, 0, 2]  # Bangla 2 is 2, and not 23


def test_lines_broken_by_the_page_are_joined() -> None:
    page = (
        "vital. Elicitation is not used merely for information gathering,\n"
        "but it can also be used to solidify your pretext, and social engi-\n"
        "neering needs it. All\n"
        "of this depends on a model."
    )
    assert passage_windows(page, size=1, stride=1) == [
        "vital.",
        "Elicitation is not used merely for information gathering, but it can also be used to "
        "solidify your pretext, and social engineering needs it.",
        "All",  # a short line may be a title, so it is left alone
        "of this depends on a model.",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "This is a long line that ends its sentence right here.\nThe next one starts.",
        "These are the things that every new member must bring:\nbadge",
        "This long line comes before a list without any ending\n- badge\n- laptop",
        "This long line comes before a list without any ending\n1. badge\n2) laptop",
        "This long line comes before a list without any ending\n\nA new paragraph",
        "| a table row that is quite long | and has two cells |\n| next | row |",
        "## A Markdown heading that is longer than forty characters\nThe text below it",
        "Short title\nThe text below it",
    ],
)
def test_lines_broken_by_the_writer_stay(text: str) -> None:
    assert join_wrapped_lines(text) == text


def test_a_capital_after_a_hyphen_keeps_it() -> None:
    text = "The people who lived there then are known as Anglo-\nSaxons today."
    assert join_wrapped_lines(text).endswith("known as Anglo-Saxons today.")


@pytest.mark.parametrize(
    "mark",
    ["●", "○", "■", "▪", "◦", "‣", "➢", "✓", "–", "\uf0b7", "o", "•", "a)", "iv.", "1.2", "3.1."],
)
def test_pdf_list_items_stay_apart(mark: str) -> None:
    lines = [f"{mark} Led a team that moved the {x} service to the cloud" for x in ("mail", "web")]
    assert join_wrapped_lines("\n".join(lines)) == "\n".join(lines)


def test_a_line_that_starts_with_the_end_of_a_sentence_is_joined() -> None:
    text = "Every member of the team has to know and follow\nit. All of the rest is up to you."
    assert "follow it. All" in join_wrapped_lines(text)


def test_a_short_printed_passage_gives_its_joined_form() -> None:
    page = "Staff may work from home on three days of every\nweek."  # the caller scores it as it is
    assert passage_windows(page) == ["Staff may work from home on three days of every week."]
