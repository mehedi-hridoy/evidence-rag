"""Tests for the fixed-size token chunker (ING-3). Expected values hand-derived.

Helper: words w0..w9 joined by single spaces; token i is the i-th word. Window [a:b)
means tokens a..b-1. Final window rule: stop after the window that reaches the last token.
"""

import re
import uuid
from collections.abc import Sequence

import pytest

from evidencerag.core.chunking.fixed import VERSION, FixedChunkerConfig, chunk_fixed
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId

DOC = DocumentId(uuid.UUID(int=1))
xfail_scaffold = pytest.mark.xfail(raises=NotImplementedError, strict=True)


def ws_tokens(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]


def run(text: str, size: int, overlap: int, sections: Sequence[Section] | None = None):
    sections = sections or [Section(heading_path=(), start=0, end=len(text))]
    return chunk_fixed(
        document_id=DOC,
        text=text,
        sections=sections,
        tokens=ws_tokens(text),
        config=FixedChunkerConfig(chunk_tokens=size, overlap_tokens=overlap),
    )


def words(n: int) -> list[str]:
    return [f"w{i}" for i in range(n)]


def expected_texts(ws: list[str], windows: list[tuple[int, int]]) -> list[str]:
    return [" ".join(ws[a:b]) for a, b in windows]


def test_version_exported() -> None:
    assert VERSION
    assert isinstance(VERSION, str)


# --- config validation (implemented, passing) ---


def test_config_valid() -> None:
    assert FixedChunkerConfig(chunk_tokens=4, overlap_tokens=0).stride == 4
    assert FixedChunkerConfig(chunk_tokens=4, overlap_tokens=3).stride == 1


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (-1, 0), (4, -1), (4, 4), (4, 5)])
def test_config_invalid(size: int, overlap: int) -> None:
    with pytest.raises(ValueError):
        FixedChunkerConfig(chunk_tokens=size, overlap_tokens=overlap)


# --- chunker (scaffold, xfail until implemented) ---


@xfail_scaffold
def test_no_overlap_short_tail() -> None:
    # 10 tokens, size 4, stride 4: [0:4) [4:8) [8:10) -> counts 4, 4, 2
    ws = words(10)
    chunks = run(" ".join(ws), 4, 0)
    assert [c.text for c in chunks] == expected_texts(ws, [(0, 4), (4, 8), (8, 10)])
    assert [c.token_count for c in chunks] == [4, 4, 2]
    assert [c.ord for c in chunks] == [0, 1, 2]


@xfail_scaffold
def test_overlap_1() -> None:
    # 10 tokens, size 4, stride 3: starts 0,3,6 -> [0:4) [3:7) [6:10); the last reaches
    # token 10, so no window at start 9 (would be a 1-token duplicate tail).
    ws = words(10)
    chunks = run(" ".join(ws), 4, 1)
    assert [c.text for c in chunks] == expected_texts(ws, [(0, 4), (3, 7), (6, 10)])
    assert [c.token_count for c in chunks] == [4, 4, 4]


@xfail_scaffold
def test_overlap_2() -> None:
    # stride 2: starts 0,2,4,6 -> [0:4) [2:6) [4:8) [6:10); start 8 would give [8:10),
    # fully covered by the previous window, so it is not emitted.
    ws = words(10)
    chunks = run(" ".join(ws), 4, 2)
    assert [c.text for c in chunks] == expected_texts(ws, [(0, 4), (2, 6), (4, 8), (6, 10)])


@xfail_scaffold
def test_exact_multiple() -> None:
    # 8 tokens, size 4, overlap 0: [0:4) [4:8), no empty third window.
    ws = words(8)
    chunks = run(" ".join(ws), 4, 0)
    assert [c.text for c in chunks] == expected_texts(ws, [(0, 4), (4, 8)])
    # with overlap 2 (stride 2): [0:4) [2:6) [4:8), stop (reached the end).
    chunks = run(" ".join(ws), 4, 2)
    assert [c.text for c in chunks] == expected_texts(ws, [(0, 4), (2, 6), (4, 8)])


@xfail_scaffold
def test_fewer_tokens_than_chunk_size() -> None:
    # 3 tokens, size 4: a single short chunk [0:3).
    ws = words(3)
    chunks = run(" ".join(ws), 4, 1)
    assert [c.text for c in chunks] == ["w0 w1 w2"]
    assert chunks[0].token_count == 3
    assert (chunks[0].start, chunks[0].end) == (0, 8)


@xfail_scaffold
def test_zero_tokens() -> None:
    assert run("   \n  ", 4, 1) == []


@xfail_scaffold
def test_offsets_contract_and_no_stripping() -> None:
    # Leading/trailing whitespace between tokens must not leak: chunk starts at the first
    # token's start and ends at the last token's end, interior whitespace preserved.
    text = "  alpha   beta\n\ngamma\tdelta epsilon  "
    chunks = run(text, 2, 1)
    assert chunks
    for c in chunks:
        assert text[c.start : c.end] == c.text
        assert not c.text[0].isspace() and not c.text[-1].isspace()
    # tokens: alpha(2,7) beta(10,14) gamma(16,21) delta(22,27) epsilon(28,35)
    # size 2 stride 1: [0:2) [1:3) [2:4) [3:5)
    assert [(c.start, c.end) for c in chunks] == [(2, 14), (10, 21), (16, 27), (22, 35)]
    assert chunks[0].text == "alpha   beta"


@xfail_scaffold
def test_heading_path_from_section_of_start() -> None:
    # "# A\none two\n" is chars 0..12 (section A); "# B\nthree four five" is 12..end.
    text = "# A\none two\n# B\nthree four five"
    sections = [
        Section(heading_path=("A",), start=0, end=12),
        Section(heading_path=("B",), start=12, end=len(text)),
    ]
    # tokens: # A one two # B three four five (9); size 4 overlap 0:
    # [0:4) starts at 0 -> A; [4:8) "# B three four" starts at 12 -> B; [8:9) "five" -> B
    chunks = run(text, 4, 0, sections)
    assert [c.heading_path for c in chunks] == [("A",), ("B",), ("B",)]
    # size 3 overlap 0: [3:6) = "two # B" starts at 8 (section A) but reaches into B.
    chunks = run(text, 3, 0, sections)
    assert [c.heading_path for c in chunks] == [("A",), ("A",), ("B",)]
    assert chunks[1].text == "two\n# B"
    assert chunks[1].end > 12


@xfail_scaffold
def test_non_ascii_offsets_are_code_points() -> None:
    ws = ["héllo", "wörld", "日本語", "テスト", "ñandú"]
    text = " ".join(ws)
    # size 2 overlap 0: [0:2) [2:4) [4:5)
    chunks = run(text, 2, 0)
    assert [c.text for c in chunks] == ["héllo wörld", "日本語 テスト", "ñandú"]
    assert [(c.start, c.end) for c in chunks] == [(0, 11), (12, 19), (20, 25)]
    assert all(text[c.start : c.end] == c.text for c in chunks)


@xfail_scaffold
def test_deterministic() -> None:
    text = " ".join(words(25))
    assert run(text, 6, 2) == run(text, 6, 2)


@xfail_scaffold
def test_full_coverage_and_overlap_property() -> None:
    text = " ".join(words(37))
    size, overlap = 5, 2
    chunks = run(text, size, overlap)
    toks = ws_tokens(text)
    assert chunks[0].start == toks[0][0]
    assert chunks[-1].end == toks[-1][1]
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        assert nxt.start > prev.start
        assert nxt.start <= prev.end  # no gaps
    assert all(c.token_count <= size for c in chunks)


@xfail_scaffold
def test_document_id_propagated() -> None:
    assert all(c.document_id == DOC for c in run(" ".join(words(6)), 2, 0))


@xfail_scaffold
def test_size_one_and_single_token() -> None:
    ws = words(3)
    chunks = run(" ".join(ws), 1, 0)
    assert [c.text for c in chunks] == ws
    assert [c.token_count for c in chunks] == [1, 1, 1]
    single = run("only", 4, 3)
    assert [(c.text, c.start, c.end, c.token_count) for c in single] == [("only", 0, 4, 1)]


@xfail_scaffold
@pytest.mark.parametrize(
    ("spans", "size"),
    [
        ([(0, 1), (2, 2), (3, 4)], 4),  # zero-length span inside an otherwise valid window
        ([(0, 99)], 2),  # past end of text
        ([(-1, 2)], 2),  # negative start
        ([(3, 5), (0, 2)], 1),  # unsorted
        ([(0, 3), (2, 5)], 2),  # overlapping
    ],
)
def test_invalid_spans_raise(spans: list[tuple[int, int]], size: int) -> None:
    # The chunker must validate spans itself; the message prefix is part of its contract.
    with pytest.raises(ValueError, match="invalid token spans"):
        chunk_fixed(
            document_id=DOC,
            text="abcdef",
            sections=[Section(heading_path=(), start=0, end=6)],
            tokens=spans,
            config=FixedChunkerConfig(chunk_tokens=size, overlap_tokens=0),
        )


@xfail_scaffold
def test_window_properties_exhaustive_small() -> None:
    for n in range(0, 13):
        for size in range(1, 6):
            for overlap in range(size):
                text = " ".join(words(n)) if n else "  "
                sections = [Section(heading_path=(), start=0, end=len(text))]
                chunks = run(text, size, overlap, sections)
                toks = ws_tokens(text)
                if n == 0:
                    assert chunks == []
                    continue
                members = [
                    {i for i, (a, b) in enumerate(toks) if c.start <= a and b <= c.end}
                    for c in chunks
                ]
                for c, m in zip(chunks, members, strict=True):
                    assert c.token_count == len(m)
                    assert c.token_count <= size
                assert set().union(*members) == set(range(n))  # every token covered
                for prev, nxt in zip(members, members[1:], strict=False):
                    assert len(prev & nxt) == overlap
                    assert not nxt <= prev  # no window inside the previous one
                assert all(len(m) == size for m in members[:-1])
                assert chunks[-1].end == toks[-1][1]
