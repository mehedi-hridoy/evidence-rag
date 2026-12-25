"""Requests about a whole document, and the passages read for them (ADR-0060)."""

import pytest

from evidencerag.core.overview import match_overview, name_documents, spread

FILES = ["Jr Engineer_CV.pdf", "lease-2024.pdf", "notes.md"]


@pytest.mark.parametrize(
    "text",
    [
        "summerize this pdf",
        "Summarize this PDF.",
        "summarise",
        "can you please summarize the document for me?",
        "tell me what is here",
        "What is this document about?",
        "what's in this file",
        "Give me the key points",
        "explain this pdf",
        "what is this pdf about please",
        "give me an overview about this document",
        "can you tell me about this document, a short summary",
        "tl;dr summary",
        "এই নথির সারাংশ দাও",
        "এই ফাইলে কী আছে?",
        "মূল বিষয়গুলো বলো",
        "ei pdf er summary dao",
        "ei file e ki ache",
    ],
)
def test_overview_requests_are_about_the_newest_document(text: str) -> None:
    assert match_overview(text, FILES) == (0,)


@pytest.mark.parametrize(
    "text",
    [
        "Summarize the refund policy",
        "What is this clause about?",
        "what does the document say about parking",
        "What does the document say about it?",
        "what does the document say about this",
        "what does this file say about that",
        "what is in this document about it",
        "what is the main idea of chapter three",
        "How long is it?",
        "explain path parameters",
        "What is the summary judgment standard?",
        "tell me about yourself",
        "what is the file size limit",
        "সুন্দরবন কোন কোন জেলায় বিস্তৃত?",
        "চুক্তির মেয়াদ কত?",
        "hi",
        "?",
        "",
    ],
)
def test_questions_about_something_in_a_document_are_searched(text: str) -> None:
    assert match_overview(text, FILES) is None


def test_a_named_file_and_all_files() -> None:
    assert match_overview("summarize lease-2024.pdf", FILES) == (1,)
    assert match_overview("give me an overview of lease 2024", FILES) == (1,)
    assert match_overview("summarise all these documents", FILES) == (0, 1, 2)
    assert match_overview("summarise this", []) == ()


def test_a_file_name_after_about_is_the_subject_of_a_question() -> None:
    files = ["leave.pdf", "handbook.pdf"]
    assert match_overview("what does the handbook say about leave", files) is None
    assert match_overview("what is the handbook about", files) == (1,)


def test_a_book_is_named_by_the_start_of_its_title() -> None:
    files = ["Social Engineering_ The Art.pdf", "Gray Hat Python - Python Programming (2009).pdf"]
    assert match_overview("summarise Gray Hat Python", files) == (1,)
    assert match_overview("give me a summary of social engineering", files) == (0,)
    assert match_overview("explain social engineering", files) is None  # the subject
    assert match_overview("tell me about this book", files) == (0,)
    assert match_overview("what is the story of this book", files) == (0,)


def test_the_longest_name_wins_across_files() -> None:
    reports = ["Annual Report 2024.pdf", "Annual Report Summary.pdf"]
    assert match_overview("summarise annual report summary", reports) == (1,)
    hats = ["Black Hat Go.pdf", "Black Hat Python.pdf"]
    assert match_overview("summarise black hat python", hats) == (1,)
    assert name_documents("chapter 1 of black hat go", hats) == ("chapter 1 of document", [0])
    attacks = ["Social Engineering Attacks Explained.pdf"]
    assert match_overview("explain social engineering attacks", attacks) is None


def test_spread() -> None:
    assert spread([100] * 4, 1000) == [0, 1, 2, 3]
    assert spread([100] * 9, 300) == [0, 4, 8]
    assert spread([100] * 9, 250) == [0, 8]
    assert spread([5000], 100) == [0]
    assert spread([5000, 5000], 100) == [0]
    assert spread([], 100) == []
    assert spread([10, 500, 10], 30) == [0, 2]


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("in 1 line, what is this collection about?", (0, 1)),
        ("what is this collection about", (0, 1)),
        ("summarise this file in two sentences", (0,)),
        ("এই কালেকশনটি কী নিয়ে?", (0, 1)),
        ("ফাইলগুলো কী নিয়ে?", (0, 1)),
        ("summarise article 5", None),
        ("what is the stamp collection about", None),
        ("what does the collection say about rent?", None),
    ],
)
def test_collections_and_lengths(text: str, want: tuple[int, ...] | None) -> None:
    assert match_overview(text, ["lease.pdf", "tiger.pdf"]) == want
