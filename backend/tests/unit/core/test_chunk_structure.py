"""Tests for the structure-aware chunker (ING-3). Words are tokens; sections hand-built."""

import random
import re
import uuid

import pytest

from evidencerag.core.chunking.structure import VERSION, StructureChunkerConfig, chunk_structure
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId

DOC = DocumentId(uuid.UUID(int=1))


def ws_tokens(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]


def build(parts: list[tuple[tuple[str, ...], int]]) -> tuple[str, list[Section]]:
    """parts: (heading_path, n_words). Each section is 'w w w ' words, tiling the text."""
    text, sections, k = "", [], 0
    for path, n in parts:
        seg = "".join(f"w{k + i} " for i in range(n))
        sections.append(Section(heading_path=path, start=len(text), end=len(text) + len(seg)))
        text += seg
        k += n
    return text, sections


def run(text, sections, size, overlap=0):
    return chunk_structure(
        document_id=DOC,
        text=text,
        sections=sections,
        tokens=ws_tokens(text),
        config=StructureChunkerConfig(chunk_tokens=size, overlap_tokens=overlap),
    )


def test_version() -> None:
    assert VERSION == "structure-1"


def test_empty_and_invalid() -> None:
    assert run("", [], 3) == []
    with pytest.raises(ValueError, match="invalid token spans"):
        chunk_structure(
            document_id=DOC,
            text="ab",
            sections=[],
            tokens=[(0, 5)],
            config=StructureChunkerConfig(chunk_tokens=2, overlap_tokens=0),
        )


def test_config_validation() -> None:
    with pytest.raises(ValueError):
        StructureChunkerConfig(chunk_tokens=0, overlap_tokens=0)
    with pytest.raises(ValueError):
        StructureChunkerConfig(chunk_tokens=3, overlap_tokens=3)


def test_small_siblings_merge_up_to_budget() -> None:
    # A>x (2), A>y (2), A>z (2), budget 5: x+y = 4 fits, +z = 6 does not -> [x,y] [z]
    text, secs = build([(("A", "x"), 2), (("A", "y"), 2), (("A", "z"), 2)])
    chunks = run(text, secs, 5)
    assert [c.token_count for c in chunks] == [4, 2]
    assert [c.heading_path for c in chunks] == [("A", "x"), ("A", "z")]
    assert chunks[0].text == "w0 w1 w2 w3"


def test_top_level_boundary_never_crossed() -> None:
    text, secs = build([(("A",), 1), (("B",), 1)])
    chunks = run(text, secs, 10)
    assert [c.heading_path for c in chunks] == [("A",), ("B",)]


def test_preamble_not_merged_with_first_heading() -> None:
    text, secs = build([((), 1), (("A",), 1)])
    assert len(run(text, secs, 10)) == 2


def test_parent_intro_merges_with_descendants() -> None:
    # A (1), A>B (1), A>B>C (1), budget 5 -> one chunk under A; budget 2 -> [A, A>B] [A>B>C]
    text, secs = build([(("A",), 1), (("A", "B"), 1), (("A", "B", "C"), 1)])
    chunks = run(text, secs, 5)
    assert [(c.heading_path, c.token_count) for c in chunks] == [(("A",), 3)]
    chunks = run(text, secs, 2)
    assert [c.token_count for c in chunks] == [2, 1]
    assert chunks[1].heading_path == ("A", "B", "C")


def test_descendants_do_not_cross_top_level() -> None:
    text, secs = build([(("A",), 1), (("A", "B"), 1), (("B",), 1), (("B", "x"), 1)])
    assert [c.heading_path for c in run(text, secs, 10)] == [("A",), ("B",)]


def test_different_parents_do_not_merge() -> None:
    text, secs = build([(("A", "x"), 1), (("A", "y", "z"), 1)])
    assert len(run(text, secs, 10)) == 2


def test_oversized_section_split_with_overlap_only_inside() -> None:
    # A (1 word), B (7 words) budget 3 overlap 1: stride 2 -> windows [0:3] [2:5] [4:7]
    # within B (tokens 1..7): [1,4) [3,6) [5,8)
    text, secs = build([(("A",), 1), (("B",), 7)])
    chunks = run(text, secs, 3, 1)
    assert [c.text for c in chunks] == [
        "w0",
        "w1 w2 w3",
        "w3 w4 w5",
        "w5 w6 w7",
    ]
    assert [c.ord for c in chunks] == [0, 1, 2, 3]
    assert all(c.heading_path == ("B",) for c in chunks[1:])


def test_sections_without_tokens_skipped() -> None:
    text, secs = build([(("A",), 0 + 1), (("B",), 1)])
    secs = [secs[0], Section(heading_path=("C",), start=len(text), end=len(text) + 1), *secs[1:]]
    # not tiling-correct but chunker only needs starts; the empty-token section is ignored
    assert run(text, [secs[0], secs[2]], 5)[0].heading_path == ("A",)


def test_properties_random_documents() -> None:
    rng = random.Random(7)
    for _ in range(200):
        parts = []
        for _ in range(rng.randint(1, 8)):
            depth = rng.randint(0, 3)
            path = tuple(rng.choice("ABC") + str(d) for d in range(depth))
            parts.append((path, rng.randint(1, 9)))
        text, secs = build(parts)
        size = rng.randint(1, 8)
        overlap = rng.randint(0, size - 1)
        toks = ws_tokens(text)
        chunks = run(text, secs, size, overlap)
        assert chunks == run(text, secs, size, overlap)  # deterministic
        covered = set()
        for c in chunks:
            assert text[c.start : c.end] == c.text
            assert c.token_count <= size
            assert len(ws_tokens(c.text)) == c.token_count
            covered.update(i for i, (a, b) in enumerate(toks) if c.start <= a and b <= c.end)
        assert covered == set(range(len(toks)))
        assert [c.ord for c in chunks] == list(range(len(chunks)))
        # no chunk crosses a top-level boundary
        tops = [s.heading_path[:1] for s in secs]
        for c in chunks:
            inside = {
                s.heading_path[:1]
                for s in secs
                if s.start < c.end and c.start < s.end and ws_tokens(text[s.start : s.end])
            }
            assert len(inside) == 1, (c, tops)
