"""#143: chunk boundaries must not split a Bangla grapheme cluster.

FINDING (reported, not fixed): ``chunk_fixed`` / ``chunk_structure`` cut at token spans, and the
e5 (XLM-R sentencepiece) tokenizer emits spans inside clusters, so chunk edges can land between
a consonant and its vowel sign, or right after a hasanta. These tests encode the requirement and
are ``xfail(strict=True)`` until the chunker snaps boundaries; remove the marks when it does.
"""

import unicodedata
import uuid
from collections.abc import Callable

import pytest

from evidencerag.core.chunking.fixed import FixedChunkerConfig, chunk_fixed
from evidencerag.core.chunking.structure import StructureChunkerConfig, chunk_structure
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId

HASANTA = "\u09cd"
ZWJ, ZWNJ = "\u200d", "\u200c"

# conjuncts (ক্ষ, স্ত, ন্দ), vowel signs (ি ু ে ো ৗ), hasanta, ya-phala, ZWJ, anusvara/visarga
BANGLA = (
    "বিজ্ঞানীরা পরীক্ষা করে দেখেছেন যে সুন্দরবনের বৃক্ষ ও প্রাণীর সম্পর্ক অত্যন্ত গভীর। "
    "রাষ্ট্রীয় ব্যবস্থাপনায় শিক্ষার্থীদের মনস্তত্ত্ব নিয়ে গবেষণা হচ্ছে। "
    "র\u200d্যাব এবং কর্মক্ষেত্রে সংস্কৃতি, দুঃখ ও বিশ্বাস নিয়ে আলোচনা চলে। "
) * 4


def is_unsafe_boundary(text: str, i: int) -> bool:
    """True when cutting between text[i-1] and text[i] splits a grapheme cluster."""
    if i <= 0 or i >= len(text):
        return False
    nxt, prev = text[i], text[i - 1]
    return unicodedata.category(nxt) in {"Mn", "Mc"} or nxt in {ZWJ, ZWNJ} or prev in {HASANTA, ZWJ}


@pytest.mark.parametrize(
    ("text", "i", "unsafe"),
    [
        ("কি", 1, True),  # before vowel sign
        ("ক্ষ", 2, True),  # after hasanta
        ("ক্ষ", 1, True),  # before hasanta (Mn)
        ("র\u200d্য", 1, True),  # before ZWJ
        ("কখ", 1, False),  # between two base consonants
        ("ক খ", 2, False),  # after space
    ],
)
def test_boundary_predicate(text: str, i: int, unsafe: bool) -> None:
    assert is_unsafe_boundary(text, i) is unsafe


def _codepoint_spans(text: str) -> list[tuple[int, int]]:
    """Worst-case tokenizer: one token per non-space code point."""
    return [(i, i + 1) for i, ch in enumerate(text) if not ch.isspace()]


def _fixed(text: str, spans: list[tuple[int, int]], n: int) -> list[Chunk]:
    return chunk_fixed(
        document_id=DocumentId(uuid.uuid4()),
        text=text,
        sections=[Section(heading_path=(), start=0, end=len(text))],
        tokens=spans,
        config=FixedChunkerConfig(chunk_tokens=n, overlap_tokens=n // 5),
    )


def _structure(text: str, spans: list[tuple[int, int]], n: int) -> list[Chunk]:
    return chunk_structure(
        document_id=DocumentId(uuid.uuid4()),
        text=text,
        sections=[Section(heading_path=(), start=0, end=len(text))],
        tokens=spans,
        config=StructureChunkerConfig(chunk_tokens=n, overlap_tokens=n // 5),
    )


def _unsafe_edges(text: str, chunks: list[Chunk]) -> list[int]:
    return [e for c in chunks for e in (c.start, c.end) if is_unsafe_boundary(text, e)]


@pytest.mark.xfail(strict=True, reason="#143 finding: chunkers cut at raw token spans")
@pytest.mark.parametrize("make", [_fixed, _structure], ids=["fixed", "structure"])
@pytest.mark.parametrize("n", [7, 13, 20])
def test_codepoint_tokens_never_split_a_cluster(
    make: Callable[[str, list[tuple[int, int]], int], list[Chunk]], n: int
) -> None:
    chunks = make(BANGLA, _codepoint_spans(BANGLA), n)
    assert chunks
    assert _unsafe_edges(BANGLA, chunks) == []


@pytest.mark.model
@pytest.mark.xfail(strict=True, reason="#143 finding: e5 tokenizer spans fall inside clusters")
@pytest.mark.parametrize("n", [20, 50])
def test_real_e5_tokenizer_spans_never_split_a_cluster(n: int) -> None:
    from evidencerag.adapters.embedders.e5_tokenizer import E5Tokenizer

    spans = E5Tokenizer().token_spans(BANGLA)
    chunks = _fixed(BANGLA, spans, n)
    assert _unsafe_edges(BANGLA, chunks) == []
