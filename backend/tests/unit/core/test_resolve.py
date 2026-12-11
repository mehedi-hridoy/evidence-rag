"""Scaffold tests for evidence resolution (EVAL-1). Remove each xfail as the resolver lands."""

import re
from uuid import UUID

import pytest

from evidencerag.core.evaluation.resolve import AmbiguousEvidence, EvidenceNotFound, resolve
from evidencerag.domain.evidence import EvidenceQuote, EvidenceSpan
from evidencerag.domain.ids import DocumentId, QuestionId

DOC_ID = DocumentId(UUID("00000000-0000-0000-0000-000000000001"))
QID = QuestionId("fa-017")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _resolve(text: str, quote: str, doc: str = "tutorial/first-steps.md") -> EvidenceSpan:
    return resolve(EvidenceQuote(doc=doc, text=quote), text, document_id=DOC_ID, question_id=QID)


def _check(text: str, quote: str, start: int, end: int) -> None:
    span = _resolve(text, quote)
    assert (span.document_id, span.start, span.end) == (DOC_ID, start, end)
    # Invariant: the slice is the original substring and matches the quote modulo whitespace.
    assert _norm(text[span.start : span.end]) == _norm(quote)


def test_exact_unique() -> None:
    # "Alpha beta " is 11 chars -> "gamma" starts at 11, ends at 16.
    text = "Alpha beta gamma delta."
    assert text.index("gamma") == 11
    _check(text, "gamma", 11, 16)


def test_exact_at_offset_zero() -> None:
    _check("Alpha beta gamma", "Alpha", 0, 5)


def test_exact_at_end_of_text() -> None:
    # len("Alpha beta gamma") == 16; "gamma" is the last 5 chars -> 11..16 (end == len(text)).
    text = "Alpha beta gamma"
    assert len(text) == 16
    _check(text, "gamma", 11, 16)


def test_extra_internal_whitespace_in_quote() -> None:
    # "Use " = 4 -> start 4. Original "dependency injection" is 10 + 1 + 9 = 20 -> end 24.
    text = "Use dependency injection now."
    assert text.index("dependency") == 4
    _check(text, "dependency   injection", 4, 24)


def test_extra_internal_whitespace_in_text() -> None:
    # "Use " = 4. Original "dependency   injection" = 10 + 3 + 9 = 22 -> end 26.
    text = "Use dependency   injection now."
    assert text.index("dependency") == 4
    _check(text, "dependency injection", 4, 26)


def test_newline_in_text_space_in_quote() -> None:
    # "Line " = 5 -> start 5. Original "one\nline two" = 3+1+4+1+3 = 12 -> end 17.
    text = "Line one\nline two here."
    assert text[5:17] == "one\nline two"
    _check(text, "one line two", 5, 17)


def test_tabs_in_text() -> None:
    # "x " = 2 -> start 2. Original "a\tb\t\tc" = 1+1+1+2+1 = 6 -> end 8.
    text = "x a\tb\t\tc y"
    assert text[2:8] == "a\tb\t\tc"
    _check(text, "a b c", 2, 8)


def test_quote_edge_whitespace_is_stripped() -> None:
    # Decision: strip the quote first. "foo " = 4 -> "bar" is 4..7, no spaces in the span.
    text = "foo bar baz"
    _check(text, "  bar \n", 4, 7)


def test_not_found_names_question_doc_and_prefix() -> None:
    quote = "this passage is not in the document " + "x" * 80
    with pytest.raises(EvidenceNotFound) as exc:
        _resolve("Alpha beta gamma", quote, doc="a/b.md")
    msg = str(exc.value)
    assert "fa-017" in msg
    assert "a/b.md" in msg
    assert quote[:60] in msg
    assert quote[:61] not in msg  # prefix capped at 60 chars


def test_duplicate_text_is_ambiguous() -> None:
    # "cat sat" occurs at 0 and at 13 ("cat sat. the " is 13 chars).
    text = "cat sat. the cat sat."
    assert text.count("cat sat") == 2
    with pytest.raises(AmbiguousEvidence) as exc:
        _resolve(text, "cat sat", doc="a/b.md")
    msg = str(exc.value)
    assert "fa-017" in msg
    assert "a/b.md" in msg
    assert "cat sat" in msg


def test_overlapping_exact_matches_are_ambiguous() -> None:
    # "aXa" matches at 0..3 and 2..5 in "aXaXa" (overlapping, counted).
    with pytest.raises(AmbiguousEvidence):
        _resolve("aXaXa", "aXa")


def test_leading_document_whitespace_keeps_map_correct() -> None:
    # "\n\n" = 0..2, two spaces = 2..4, "foo" = 4..7, "\t" = 7, "bar" = 8..11 -> (4, 11).
    text = "\n\n  foo\tbar baz"
    assert text[4:11] == "foo\tbar"
    _check(text, "foo bar", 4, 11)


def test_normalised_duplicates_are_ambiguous() -> None:
    # No exact "a b"; normalised text "a b and a b" has two matches (0..3 and 8..11).
    with pytest.raises(AmbiguousEvidence):
        _resolve("a\nb and a\tb", "a b")


def test_nbsp_counts_as_whitespace() -> None:
    # NBSP (U+00A0) at index 3 collapses like a space: "foo\u00a0bar" is 0..7.
    text = "foo\u00a0bar baz"
    assert text[0:7] == "foo\u00a0bar"
    _check(text, "foo bar", 0, 7)


def test_exact_unique_wins_over_ambiguous_normalised() -> None:
    # Indexes: a0 ' '1 b2 ' '3 a4 n5 d6 ' '7 a8 \n9 b10.
    # Exact "a b" occurs once (0..3); normalised search would also hit "a\nb" (8..11).
    text = "a b and a\nb"
    assert text.count("a b") == 1
    _check(text, "a b", 0, 3)


def test_non_ascii_offsets_are_code_points() -> None:
    # "naïve café — résumé ok": "résumé ok" starts at 13 and runs to the end (len 22).
    text = "naïve café — résumé ok"
    assert (text.index("résumé ok"), len(text)) == (13, 22)
    _check(text, "résumé ok", 13, 22)


def test_non_bmp_and_normalised_match() -> None:
    # The emoji is ONE code point (UTF-16 would say 2, UTF-8 bytes 4). "😀 " = 2 -> start 2.
    # Original "café\nbar" = 4+1+3 = 8 -> end 10.
    text = "😀 café\nbar baz"
    assert text[2:10] == "café\nbar"
    _check(text, "café bar", 2, 10)


def test_whitespace_only_quote_is_value_error() -> None:
    # EvidenceQuote forbids "", so the empty-after-strip case is whitespace-only.
    with pytest.raises(ValueError) as exc:
        _resolve("Alpha beta", "  \n\t ")
    assert not isinstance(exc.value, EvidenceNotFound | AmbiguousEvidence)


# --- Tech-lead review probes (edge cases not covered above) ---


def test_crlf_in_text_space_in_quote() -> None:
    # "x " = 2 -> start 2. Original "one\r\ntwo" = 3+2+3 = 8 -> end 10.
    text = "x one\r\ntwo y"
    assert text[2:10] == "one\r\ntwo"
    _check(text, "one two", 2, 10)


def test_quote_side_tab_and_nbsp_match_plain_space() -> None:
    # No exact match; the quote's " \t" run collapses to one space -> "foo bar" at 0..7.
    _check("foo bar baz", "foo \tbar", 0, 7)


def test_overlapping_normalised_matches_are_ambiguous() -> None:
    # No exact "a  a"; normalised "a a" hits "a a a" at 0 and 2 (overlapping, counted).
    with pytest.raises(AmbiguousEvidence):
        _resolve("a a a", "a  a")


def test_quote_longer_than_text_is_not_found() -> None:
    with pytest.raises(EvidenceNotFound):
        _resolve("ab", "abc")


def test_trailing_document_whitespace_not_in_span() -> None:
    # "foo\n bar" = 3+2+3 = 8 -> (0, 8); the trailing " \n" stays outside the span.
    text = "foo\n bar \n"
    assert text[0:8] == "foo\n bar"
    _check(text, "foo bar", 0, 8)
