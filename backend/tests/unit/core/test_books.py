"""Chapters, contents pages and introductions of book-length documents (ADR-0061)."""

import time

import pytest

from evidencerag.core.books import (
    asks_for_contents,
    asks_for_library,
    book_passages,
    chapter_number,
    chapters_of,
    contents_titles,
    introduction,
    match_chapter,
    outline_titles,
)
from evidencerag.domain.document import Section


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("tell me about chapter 1", 1),
        ("Summarise chapter 3", 3),
        ("chapter one", 1),
        ("What happens in chapter 2?", 2),
        ("what is chapter 5 about", 5),
        ("give me a summary of chapter 12 of this book", 12),
        ("অধ্যায় ২ এর সারাংশ দাও", 2),
        ("What does chapter 2 say about ARP?", None),
        ("chapter 2 exercises", None),
        ("which chapter covers fuzzing", None),
        ("do I need chapter 2", None),
        ("is chapter 3 short", None),
        ("the 5 steps", None),
        ("", None),
    ],
)
def test_match_chapter(text: str, number: int | None) -> None:
    assert match_chapter(text) == number


def test_contents_and_library_requests() -> None:
    for text in ("list the chapters", "Table of contents", "how many chapters are there"):
        assert asks_for_contents(text), text
    for text in (
        "what does the chapter say",
        "contents of the packet",
        "what is a chapter",
        "explain chapters",
    ):
        assert not asks_for_contents(text), text
    for text in ("what books do you have?", "which files are uploaded", "list my documents"):
        assert asks_for_library(text), text
    for text in (
        "what files does linux have",
        "which book talks about python",
        "what documents can I upload",
    ):
        assert not asks_for_library(text), text


@pytest.mark.parametrize(
    ("title", "number"),
    [
        ("Chapter 1: Rough Start", 1),
        ("Chapter Twelve", 12),
        ("4: PyDbg", 4),
        ("0x300: Exploitation", 3),
        ("Chapter 10 Attacking Back-End Components", 10),
        ("1.1 Operating System Requirements", None),
        ("2016 edition", None),
        ("Preface", None),
    ],
)
def test_chapter_number(title: str, number: int | None) -> None:
    assert chapter_number(title) == number


def test_outline_uses_the_level_that_holds_the_chapters() -> None:
    entries = [
        (1, "Part I", 3),
        (2, "Chapter 1: A", 4),
        (3, "1.1 Detail", 5),
        (2, "Chapter 2: B", 9),
        (2, "Chapter 3: C", 12),
    ]
    assert outline_titles(entries) == {
        3: "Part I",
        4: "Chapter 1: A",
        9: "Chapter 2: B",
        12: "Chapter 3: C",
    }
    assert outline_titles([(1, "Cover", 1)]) == {}
    assert outline_titles([]) == {}


def test_a_printed_contents_page_is_matched_to_pdf_pages() -> None:
    contents = (
        "Contents\n1 First Things . . . . . 1\n2 Second.Part . . . . 4\nChapter 3: Last ..... 7"
    )
    pages = [(1, "Cover"), (2, contents)]
    # Printed page n is PDF page n + 2, then n + 1 after a page without text was left out.
    pages += [(3, "First Things")] + [(n + 2, f"{n} The Book\ntext") for n in (2, 3)]
    pages += [(6, "Second Part")] + [(n + 1, f"text\nThe Book {n}") for n in (6, 7, 8, 9)]
    pages += [(7, "5 The Book")]
    assert contents_titles(sorted(pages)) == {
        3: "Chapter 1: First Things",
        6: "Chapter 2: Second Part",
        8: "Chapter 3: Last",
    }
    assert contents_titles([(1, contents)]) == {}  # no page numbers to match


def _book() -> tuple[str, list[Section]]:
    parts = [
        (("Page 1",), "Contents\nIntroduction ...... 3\nOne ...... 4\nTwo ...... 9\n"),
        (("Page 2",), "Introduction\nThis book is about locks.\n"),
        (("Chapter 1: Pins", "Page 3"), "Pins. " * 20),
        (("Chapter 1: Pins", "Page 4"), "More pins. " * 20),
        (("Chapter 2: Keys", "Page 5"), "Keys. " * 20),
    ]
    text, sections = "", []
    for path, body in parts:
        sections.append(Section(heading_path=path, start=len(text), end=len(text) + len(body)))
        text += body
    return text, sections


def test_chapters_and_introduction_of_a_book() -> None:
    text, sections = _book()
    chapters = chapters_of(sections)
    assert [(c.title, c.number) for c in chapters] == [
        ("Chapter 1: Pins", 1),
        ("Chapter 2: Keys", 2),
    ]
    assert text[chapters[0].start : chapters[0].end].endswith("More pins. ")
    at = introduction(text, sections)
    assert at is not None and text[at:].startswith("Introduction\nThis book")
    assert introduction("nothing", [Section(heading_path=("Page 1",), start=0, end=7)]) is None


def test_book_passages() -> None:
    passages = [(i * 100, 10) for i in range(100)]
    picked = book_passages(passages, 100, introduction=250, chapters=[1000, 3000, 5000, 7000])
    assert picked[:5] == [2, 3, 4, 5, 6]  # the introduction, without gaps
    assert picked[5:] == [10, 30, 50, 70]  # then chapter openings
    no_chapters = book_passages(passages, 100, introduction=250, chapters=[])
    assert no_chapters[-1] == 95  # not the back pages
    assert book_passages(passages, 30, introduction=None, chapters=[]) == [0, 50, 99]
    assert book_passages([(0, 500)], 100, introduction=0, chapters=[]) == [0]
    assert book_passages([], 100, introduction=None, chapters=[]) == []


def test_a_page_of_dots_is_read_quickly() -> None:
    page = ". " * 200_000 + "x"
    started = time.perf_counter()
    assert introduction(page, [Section(heading_path=(), start=0, end=len(page))]) is None
    assert contents_titles([(1, page)]) == {}
    assert time.perf_counter() - started < 1


def test_markdown_chapters_are_the_headings_that_say_so() -> None:
    paths = [("Handbook",), ("Handbook", "Chapter 1: Pay"), ("Handbook", "Chapter 1: Pay", "Tax")]
    paths += [("Handbook", "Chapter 2: Leave"), ("Handbook", "2 Annex")]
    sections = [Section(heading_path=p, start=i, end=i + 1) for i, p in enumerate(paths)]
    found = [(c.number, c.start, c.end) for c in chapters_of(sections)]
    assert found == [(1, 1, 3), (2, 3, 4)]
