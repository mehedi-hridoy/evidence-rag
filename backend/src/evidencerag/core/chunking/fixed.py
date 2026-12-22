"""Fixed-size token chunker with overlap (PRD ING-3, ADR-012).

Pure and tokenizer-agnostic: the caller tokenizes and passes character spans.

Contract of ``chunk_fixed``:

* Windows hold ``chunk_tokens`` tokens; the window start advances by
  ``stride = chunk_tokens - overlap_tokens`` tokens.
* ``chunk.start`` is the start of the window's first token, ``chunk.end`` the end of
  its last token; ``chunk.text == text[chunk.start:chunk.end]`` exactly (no stripping).
* ``token_count`` is the number of tokens in the window; ``ord`` counts from 0.
* ``heading_path`` is the path of the section containing ``chunk.start``, even if the
  chunk runs into later sections.
* Final window rule: stop after the first window that reaches the last token. The last
  window may therefore be shorter than ``chunk_tokens``, but no extra tail window made
  only of tokens that the previous window already covered is emitted.
* No tokens -> ``[]``.
* Token spans satisfy ``0 <= start < end <= len(text)``, sorted and non-overlapping; the
  tokenizer adapter drops zero-length spans. Choice point for the implementer: invalid
  spans raise ``ValueError`` whose message starts with "invalid token spans" (default,
  tested) rather than being undefined behaviour.
* Both edges are snapped forward to extended grapheme-cluster boundaries (UAX #29, #186);
  the heading path uses the snapped start.
* A window whose snapped span equals the previous chunk's span (a whole window inside one
  grapheme cluster, only with tiny ``chunk_tokens``) is skipped, so there are no duplicate
  chunks and ``ord`` stays contiguous.
* Fixed windows may start or end mid-word, by design (the tokenizer decides the units).
"""

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from evidencerag.core.chunking.graphemes import GraphemeSnapper
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId

# Bump when chunk_fixed output can change for the same input (ADR-0027, config_hash).
# Also bump if tests/unit/core/test_graphemes.py fails after a `regex` upgrade (Unicode tables).
VERSION = "fixed-2"  # fixed-2: edges snapped to grapheme clusters (#186)

TokenSpan = tuple[int, int]  # (start, end) character offsets into the document text


@dataclass(frozen=True, slots=True, kw_only=True)
class FixedChunkerConfig:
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


def chunk_fixed(
    *,
    document_id: DocumentId,
    text: str,
    sections: Sequence[Section],
    tokens: Sequence[TokenSpan],
    config: FixedChunkerConfig,
) -> list[Chunk]:
    """Split ``text`` into overlapping token windows. See the module docstring.

    ``tokens`` are (start, end) character spans into ``text``, sorted and
    non-overlapping. ``sections`` tile ``text``. Raises ``ValueError`` on invalid spans.
    """
    prev_end = 0
    for a, b in tokens:
        if not (prev_end <= a < b <= len(text)):
            raise ValueError(f"invalid token spans: ({a}, {b}) after end {prev_end}")
        prev_end = b
    n = len(tokens)
    if n == 0:
        return []
    section_starts = [sec.start for sec in sections]
    snapper = GraphemeSnapper(text)
    chunks: list[Chunk] = []
    s = 0
    while True:
        e = min(s + config.chunk_tokens, n)
        start, end = snapper.snap(tokens[s][0], tokens[e - 1][1])
        idx = max(bisect_right(section_starts, start) - 1, 0)
        if chunks and (chunks[-1].start, chunks[-1].end) == (start, end):
            if e >= n:
                break
            s += config.stride
            continue
        chunks.append(
            Chunk(
                document_id=document_id,
                ord=len(chunks),
                start=start,
                end=end,
                token_count=e - s,
                heading_path=sections[idx].heading_path if sections else (),
                text=text[start:end],
            )
        )
        if e >= n:
            break
        s += config.stride
    return chunks
