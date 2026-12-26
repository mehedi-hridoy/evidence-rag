"""Structure-aware chunker: headings first, then size (PRD ING-3, ADR-012).

Same interface and offset contract as ``chunk_fixed`` (``chunk.text == text[start:end]``,
spans from the first to the last token of the chunk, no stripping).

Algorithm:

1. Assign every token to the section containing its start; sections without tokens vanish.
2. Group consecutive sections by top-level heading (``heading_path[0]``; ``()`` is its own
   group). A chunk never crosses a group boundary.
3. Inside a group, greedily merge adjacent sections that share the same parent
   (``heading_path[:-1]``) or descend from the chunk's first section (A, A > B,
   A > B > C) while the merged token count stays <= ``chunk_tokens``.
4. A section larger than ``chunk_tokens`` is split into fixed windows (stride
   ``chunk_tokens - overlap_tokens``); overlap exists only inside such a split section.
5. A chunk's ``heading_path`` is that of its first section.

Both edges of every chunk are snapped forward to extended grapheme-cluster boundaries
(UAX #29, #186); a window whose snapped span equals the previous chunk's is skipped.

Token spans are validated like ``chunk_fixed`` ("invalid token spans" ValueError).
"""

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from evidencerag.core.chunking.fixed import TokenSpan
from evidencerag.core.chunking.graphemes import GraphemeSnapper
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import HeadingPath, Section
from evidencerag.domain.ids import DocumentId

# Bump when chunk_structure output can change for the same input (ADR-0027, config_hash).
# Also bump if tests/unit/core/test_graphemes.py fails after a `regex` upgrade (Unicode tables).
VERSION = "structure-2"  # structure-2: edges snapped to grapheme clusters (#186)


@dataclass(frozen=True, slots=True, kw_only=True)
class StructureChunkerConfig:
    chunk_tokens: int
    overlap_tokens: int

    def __post_init__(self) -> None:
        if self.chunk_tokens < 1:
            raise ValueError("chunk_tokens must be >= 1")
        if not 0 <= self.overlap_tokens < self.chunk_tokens:
            raise ValueError("overlap_tokens must satisfy 0 <= overlap_tokens < chunk_tokens")

    @property
    def stride(self) -> int:
        return self.chunk_tokens - self.overlap_tokens


@dataclass(slots=True)
class _Unit:
    """A run of tokens [a, b) belonging to sections that may be merged."""

    path: HeadingPath
    parent: HeadingPath
    a: int
    b: int


def chunk_structure(
    *,
    document_id: DocumentId,
    text: str,
    sections: Sequence[Section],
    tokens: Sequence[TokenSpan],
    config: StructureChunkerConfig,
) -> list[Chunk]:
    """Split ``text`` along its headings, then by size. See the module docstring."""
    prev_end = 0
    for a, b in tokens:
        if not (prev_end <= a < b <= len(text)):
            raise ValueError(f"invalid token spans: ({a}, {b}) after end {prev_end}")
        prev_end = b
    n = len(tokens)
    if n == 0:
        return []
    if not sections:
        sections = [Section(heading_path=(), start=0, end=len(text))]

    # 1. token index range per non-empty section
    starts = [s.start for s in sections]
    first_tok = [0] * len(sections)
    counts = [0] * len(sections)
    for i, (ts, _) in enumerate(tokens):
        idx = max(bisect_right(starts, ts) - 1, 0)
        if counts[idx] == 0:
            first_tok[idx] = i
        counts[idx] += 1

    snapper = GraphemeSnapper(text)
    chunks: list[Chunk] = []

    def emit(path: HeadingPath, a: int, b: int) -> None:
        start, end = snapper.snap(tokens[a][0], tokens[b - 1][1])
        if chunks and (chunks[-1].start, chunks[-1].end) == (start, end):
            return  # whole window inside one cluster: no duplicate chunk
        chunks.append(
            Chunk(
                document_id=document_id,
                ord=len(chunks),
                start=start,
                end=end,
                token_count=b - a,
                heading_path=path,
                text=text[start:end],
            )
        )

    def flush(unit: _Unit) -> None:
        if unit.b - unit.a <= config.chunk_tokens:
            emit(unit.path, unit.a, unit.b)
            return
        s = unit.a
        while True:  # 4. split an oversized section into overlapping windows
            e = min(s + config.chunk_tokens, unit.b)
            emit(unit.path, s, e)
            if e >= unit.b:
                return
            s += config.stride

    cur: _Unit | None = None
    cur_top: str | None = None
    for i, sec in enumerate(sections):
        if counts[i] == 0:
            continue
        path = sec.heading_path
        top = path[0] if path else ""
        unit = _Unit(path=path, parent=path[:-1], a=first_tok[i], b=first_tok[i] + counts[i])
        # a heading-less preamble ("") and a heading titled "" cannot clash: titles are non-blank
        if (
            cur is not None
            and top == cur_top
            and (unit.parent == cur.parent or unit.path[: len(cur.path)] == cur.path)
            and cur.b - cur.a <= config.chunk_tokens
            and unit.b - cur.a <= config.chunk_tokens
        ):
            cur.b = unit.b  # 3. merge
            continue
        if cur is not None:
            flush(cur)
        cur, cur_top = unit, top
    if cur is not None:
        flush(cur)
    return chunks
