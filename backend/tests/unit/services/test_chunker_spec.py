import uuid

import pytest

from evidencerag.adapters.embedders.e5_tokenizer import E5Tokenizer
from evidencerag.core.chunking.fixed import VERSION, FixedChunkerConfig
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import ChunkerSpec, Tokenizer
from evidencerag.services.chunkers import fixed_chunker_spec


def test_fixed_spec_identity_and_run() -> None:
    spec: ChunkerSpec = fixed_chunker_spec(FixedChunkerConfig(chunk_tokens=2, overlap_tokens=1))
    assert spec.config() == {
        "chunk_tokens": 2,
        "overlap_tokens": 1,
        "name": "fixed",
        "version": VERSION,
    }
    text = "a b c"
    chunks = spec.fn(
        document_id=DocumentId(uuid.UUID(int=1)),
        text=text,
        sections=[Section(heading_path=(), start=0, end=5)],
        tokens=[(0, 1), (2, 3), (4, 5)],
    )
    assert [c.text for c in chunks] == ["a b", "b c"]


def test_e5_tokenizer_drops_empty_spans_and_fits_protocol() -> None:
    def fake(text: str, **_: object) -> dict[str, list[tuple[int, int]]]:
        return {"offset_mapping": [(0, 0), (0, 3), (4, 4), (4, 7)]}

    tok: Tokenizer = E5Tokenizer(fake)
    assert tok.token_spans("abc def") == [(0, 3), (4, 7)]
    assert tok.token_spans("") == []


@pytest.mark.model
@pytest.mark.parametrize(
    "text",
    ["emoji \U0001f600 x", "café café 日本語", "a" * 3000, "\U0001f468‍\U0001f469‍\U0001f467"],
)
def test_real_e5_spans_are_sorted_non_overlapping_and_chunkable(text: str) -> None:
    """Real fast tokenizer offsets overlap; the adapter must clamp them."""
    spans = E5Tokenizer().token_spans(text)
    assert all(0 <= a < b <= len(text) for a, b in spans)
    assert all(y[0] >= x[1] for x, y in zip(spans, spans[1:], strict=False))
    chunks = fixed_chunker_spec(FixedChunkerConfig(chunk_tokens=5, overlap_tokens=2)).fn(
        document_id=DocumentId(uuid.UUID(int=1)),
        text=text,
        sections=[Section(heading_path=(), start=0, end=len(text))],
        tokens=spans,
    )
    assert all(text[c.start : c.end] == c.text for c in chunks)


def test_e5_tokenizer_clamps_overlapping_offsets() -> None:
    def fake(text: str, **_: object) -> dict[str, list[tuple[int, int]]]:
        # standalone "▁" then word; ZWJ emoji repeating (6,7); contained span
        return {"offset_mapping": [(0, 1), (0, 3), (3, 6), (6, 7), (6, 7), (5, 7), (7, 9)]}

    spans = E5Tokenizer(fake).token_spans("x" * 9)
    assert spans == [(0, 1), (1, 3), (3, 6), (6, 7), (7, 9)]


def test_fixed_spec_rejects_oversized_window() -> None:
    with pytest.raises(ValueError, match="chunk_tokens"):
        fixed_chunker_spec(FixedChunkerConfig(chunk_tokens=501, overlap_tokens=0))
    fixed_chunker_spec(FixedChunkerConfig(chunk_tokens=500, overlap_tokens=0))


def test_structure_spec_identity_differs_from_fixed() -> None:
    from evidencerag.core.chunking import structure
    from evidencerag.core.chunking.structure import StructureChunkerConfig
    from evidencerag.services.chunkers import chunker_spec

    cfg = StructureChunkerConfig(chunk_tokens=4, overlap_tokens=1)
    spec = chunker_spec(cfg)
    assert spec.config() == {
        "chunk_tokens": 4,
        "overlap_tokens": 1,
        "name": "structure",
        "version": structure.VERSION,
    }
    fixed_spec = fixed_chunker_spec(FixedChunkerConfig(chunk_tokens=4, overlap_tokens=1))
    assert spec.config() != fixed_spec.config()
    with pytest.raises(ValueError):
        chunker_spec(StructureChunkerConfig(chunk_tokens=501, overlap_tokens=0))
