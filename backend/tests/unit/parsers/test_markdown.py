"""Scaffold tests for the Markdown parser (issue #12).

Every test that needs ``parse`` is xfail(strict) on NotImplementedError. When you
implement ``parse`` the xfails turn into XPASS failures: delete the mark as each passes.

All offsets below are hand-derived. Notation: ``"line\\n" a-b`` is the half-open range
of that line in the text.
"""

import json
import os
from pathlib import Path

import pytest

from evidencerag.adapters.parsers.markdown import PARSER_VERSION, parse
from evidencerag.domain.document import ParsedDocument

pending = pytest.mark.xfail(raises=NotImplementedError, strict=True)

REPO_ROOT = Path(__file__).resolve().parents[4]
SNAPSHOT_DIR = Path(__file__).parent / "snapshots"

Span = tuple[tuple[str, ...], int, int]


def spans(doc: ParsedDocument) -> list[Span]:
    return [(s.heading_path, s.start, s.end) for s in doc.sections]


# name -> (input bytes, expected normalised text, expected (path, start, end) list)
CASES: dict[str, tuple[bytes, str, list[Span]]] = {}

# No headings. "Just text.\n" 0-11, "\n" 11-12, "More.\n" 12-18 -> len 18.
CASES["no_headings"] = (
    b"Just text.\n\nMore.\n",
    "Just text.\n\nMore.\n",
    [((), 0, 18)],
)

# Nesting and pop-back.
# "# A\n" 0-4, "intro\n" 4-10, "## B\n" 10-15, "b\n" 15-17, "### C\n" 17-23,
# "c\n" 23-25, "## D\n" 25-30 (pops C and B), "d\n" 30-32, "# E\n" 32-36 (pops all),
# "e\n" 36-38.
NESTED = "# A\nintro\n## B\nb\n### C\nc\n## D\nd\n# E\ne\n"
CASES["nested"] = (
    NESTED.encode(),
    NESTED,
    [
        (("A",), 0, 10),
        (("A", "B"), 10, 17),
        (("A", "B", "C"), 17, 25),
        (("A", "D"), 25, 32),
        (("E",), 32, 38),
    ],
)

# Level jump H1 -> H3 gives no placeholder for H2; later H2 pops the H3.
# "# A\n" 0-4, "### C\n" 4-10, "x\n" 10-12, "## B\n" 12-17, "y\n" 17-19.
JUMP = "# A\n### C\nx\n## B\ny\n"
CASES["level_jump"] = (
    JUMP.encode(),
    JUMP,
    [(("A",), 0, 4), (("A", "C"), 4, 12), (("A", "B"), 12, 19)],
)

# Preamble before the first heading. "intro\n" 0-6, "# A\n" 6-10.
PRE = "intro\n# A\n"
CASES["preamble"] = (PRE.encode(), PRE, [((), 0, 6), (("A",), 6, 10)])

# '#' lines inside ``` and ~~~ fences are not headings.
# "# A\n" 0-4, "```\n" 4-8, "# not\n" 8-14, "```\n" 14-18, "~~~\n" 18-22,
# "# nope\n" 22-29, "~~~\n" 29-33, "## B\n" 33-38.
FENCED = "# A\n```\n# not\n```\n~~~\n# nope\n~~~\n## B\n"
CASES["fenced_code"] = (
    FENCED.encode(),
    FENCED,
    [(("A",), 0, 33), (("A", "B"), 33, 38)],
)

# Setext: "Title\n=====\n" is H1 (0-12), "body\n" 12-17, "\n" 17-18 (blank line ends the
# paragraph, so "Sub" starts a new one), "Sub\n---\n" is H2 (18-26), "more\n" 26-31.
SETEXT = "Title\n=====\nbody\n\nSub\n---\nmore\n"
CASES["setext"] = (
    SETEXT.encode(),
    SETEXT,
    [(("Title",), 0, 18), (("Title", "Sub"), 18, 31)],
)

# No trailing LF. "# A\n" 0-4, "x" 4-5.
CASES["no_trailing_lf"] = (b"# A\nx", "# A\nx", [(("A",), 0, 5)])

# Lone CR is a line ending. Normalised "# A\nx\n": 0-4, 4-6.
CASES["lone_cr"] = (b"# A\rx\r", "# A\nx\n", [(("A",), 0, 6)])

# 4-space indent is code, and '#tag' has no space after '#': neither is a heading.
# "    # code\n" 0-11, "#tag\n" 11-16.
NOT_HEADINGS = "    # code\n#tag\n"
CASES["indented_code_and_hashtag"] = (NOT_HEADINGS.encode(), NOT_HEADINGS, [((), 0, 16)])

# Up to 3 spaces of indent is still ATX. "   # A\n" is 7 chars.
CASES["atx_indent_3"] = (b"   # A\n", "   # A\n", [(("A",), 0, 7)])

# Combined fixture (used by the snapshot test).
# "---\n" 0-4, "t: 1\n" 4-9, "---\n" 9-13 (front matter, preamble () 0-13),
# "# A\n" 13-17, "```\n" 17-21, "# no\n" 21-26, "```\n" 26-30 (fence; section A 13-30),
# "Title\n=====\n" 30-42 + "x\n" 42-44 (setext H1 pops A; section Title 30-44),
# "### C\n" 44-50, "y\n" 50-52 (level jump: path (Title, C), 44-52).
COMBO = "---\nt: 1\n---\n# A\n```\n# no\n```\nTitle\n=====\nx\n### C\ny\n"
CASES["combined"] = (
    COMBO.encode(),
    COMBO,
    [
        ((), 0, 13),
        (("A",), 13, 30),
        (("Title",), 30, 44),
        (("Title", "C"), 44, 52),
    ],
)

# '---' after a blank line is a thematic break, not a setext underline.
# "# A\n" 0-4, "text\n" 4-9, "\n" 9-10, "---\n" 10-14, "after\n" 14-20.
BREAK = "# A\ntext\n\n---\nafter\n"
CASES["thematic_break"] = (BREAK.encode(), BREAK, [(("A",), 0, 20)])

# Front matter is preamble text, never a heading (and '---' is not a setext underline).
# "---\n" 0-4, "title: x\n" 4-13, "---\n" 13-17, "# A\n" 17-21, "body\n" 21-26.
FRONT = "---\ntitle: x\n---\n# A\nbody\n"
CASES["front_matter"] = (FRONT.encode(), FRONT, [((), 0, 17), (("A",), 17, 26)])

# A '#' comment inside front matter is not a heading either.
# "---\n" 0-4, "# c\n" 4-8, "---\n" 8-12, "x\n" 12-14.
FRONT_HASH = "---\n# c\n---\nx\n"
CASES["front_matter_hash"] = (FRONT_HASH.encode(), FRONT_HASH, [((), 0, 14)])

# CRLF -> LF. Normalised "# A\nx\n## B\ny\n": 0-4, 4-6, 6-11, 11-13.
CASES["crlf"] = (
    b"# A\r\nx\r\n## B\r\ny\r\n",
    "# A\nx\n## B\ny\n",
    [(("A",), 0, 6), (("A", "B"), 6, 13)],
)

# BOM stripped; offsets are into the BOM-free text. "# A\n" 0-4, "x\n" 4-6.
CASES["bom"] = (b"\xef\xbb\xbf# A\nx\n", "# A\nx\n", [(("A",), 0, 6)])

# Closing '#' sequence and surrounding spaces are not part of the heading text.
# "## B ##\n" is 8 chars, "y\n" 2 -> total 10.
CASES["closing_hashes"] = (b"## B ##\ny\n", "## B ##\ny\n", [(("B",), 0, 10)])


@pending
@pytest.mark.parametrize("name", list(CASES))
def test_sections_and_text(name: str) -> None:
    data, text, expected = CASES[name]
    doc = parse(data)
    assert doc.text == text
    assert spans(doc) == expected
    assert doc.parser_version == PARSER_VERSION


@pending
def test_empty_file_raises_value_error() -> None:
    # ParsedDocument requires non-empty text, so empty input is an error, not a doc.
    with pytest.raises(ValueError):
        parse(b"")


@pending
def test_bom_only_raises_value_error() -> None:
    with pytest.raises(ValueError):
        parse(b"\xef\xbb\xbf")


@pending
def test_invalid_utf8_raises_value_error() -> None:
    with pytest.raises(ValueError):
        parse(b"# A\n\xff\xfe\n")


@pending
@pytest.mark.parametrize("name", list(CASES))
def test_invariants_tile_and_start_with_heading(name: str) -> None:
    doc = parse(CASES[name][0])
    assert doc.sections[0].start == 0
    assert doc.sections[-1].end == len(doc.text)
    for prev, nxt in zip(doc.sections, doc.sections[1:], strict=False):
        assert prev.end == nxt.start
    for s in doc.sections:
        assert s.start < s.end
        if s.heading_path:
            first_line = doc.text[s.start : s.end].split("\n", 1)[0]
            assert s.heading_path[-1] in first_line


def test_parser_version_constant() -> None:
    assert PARSER_VERSION == "md-0.1.0"


@pending
def test_snapshot_changes_require_version_bump() -> None:
    """Fails when output changes. Fix = bump PARSER_VERSION, then regenerate the snapshot
    with UPDATE_SNAPSHOTS=1. The snapshot stores the version, so changed output with an
    unchanged version cannot be regenerated silently in review.
    """
    doc = parse(COMBO.encode())
    payload = {
        "parser_version": doc.parser_version,
        "text": doc.text,
        "sections": [
            {"heading_path": list(s.heading_path), "start": s.start, "end": s.end}
            for s in doc.sections
        ],
    }
    path = SNAPSHOT_DIR / "combined.json"
    if os.environ.get("UPDATE_SNAPSHOTS") == "1":
        old = json.loads(path.read_text()) if path.exists() else None
        if old is not None and old != payload and old["parser_version"] == PARSER_VERSION:
            pytest.fail("output changed but PARSER_VERSION was not bumped; bump it first")
        path.write_text(json.dumps(payload, indent=2) + "\n")
    expected = json.loads(path.read_text())
    assert payload == expected, "parser output changed: bump PARSER_VERSION and update snapshot"


def _manifest_paths(manifest: Path) -> list[str]:
    paths: list[str] = []
    for line in manifest.read_text().splitlines():
        first = line.split("\t", 1)[0].strip()
        if not first or first.startswith("#") or first.lower() in {"path", "file", "filename"}:
            continue
        paths.append(first)
    return paths


@pending
@pytest.mark.corpus
def test_corpus_a_parses_every_file() -> None:
    manifest = REPO_ROOT / "docs" / "corpus" / "fastapi-manifest.tsv"
    corpus = REPO_ROOT / "corpus" / "fastapi"
    if not manifest.is_file() or not corpus.is_dir():
        pytest.skip("corpus A not available (#9 not merged / not downloaded)")
    names = _manifest_paths(manifest)
    assert names, "manifest lists no files"
    for name in names:
        doc = parse((corpus / name).read_bytes())
        assert doc.parser_version == PARSER_VERSION, name
