"""Unit tests for GraphemeSnapper (#186): contract, fast path, pinned ``regex`` boundaries."""

import random
import uuid

import pytest
import regex

from evidencerag.core.chunking.fixed import FixedChunkerConfig, chunk_fixed
from evidencerag.core.chunking.graphemes import GraphemeSnapper
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId

KA_SSI = "\u0995\u09cd\u09b7\u09bf"  # conjunct ক্ষ + vowel sign i: one cluster (4 code points)
RA_YA = "\u09b0\u200d\u09cd\u09af"  # ra + ZWJ + hasanta + ya (ya-phala): one cluster
FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"  # emoji ZWJ sequence
FLAG = "\U0001f1e7\U0001f1e9"  # regional-indicator pair
HEART = "\u2764\ufe0f"  # VS16
E_ACUTE = "e\u0301"
KA_HASANTA = "\u0995\u09cd"  # text ending mid-cluster

SAMPLE = f"{KA_SSI} {RA_YA}\r\n{FAMILY}{FLAG}{HEART}{E_ACUTE}{KA_HASANTA}"

# PINNED: exact cluster ends produced by ``regex`` ``\X`` for SAMPLE. Chunk edges depend on the
# Unicode tables inside ``regex``; if this test fails after a ``regex`` upgrade, bump VERSION in
# core/chunking/fixed.py and structure.py (ADR-0027) and re-pin.
SAMPLE_CLUSTER_ENDS = [4, 5, 9, 11, 16, 18, 20, 22, 24]


def test_regex_cluster_boundaries_are_pinned() -> None:
    assert len(SAMPLE) == 24
    assert [m.end() for m in regex.finditer(r"\X", SAMPLE)] == SAMPLE_CLUSTER_ENDS


def test_crlf_edge_snaps_after_lf() -> None:
    t = "a\r\nb"
    g = GraphemeSnapper(t)
    assert g.forward(2) == 3
    assert g.backward(2) == 1
    assert g.snap(0, 2) == (0, 3)


@pytest.mark.parametrize("cluster", [FAMILY, FLAG, HEART, E_ACUTE, KA_SSI, RA_YA])
def test_clusters_are_never_split(cluster: str) -> None:
    t = "x" + cluster + "y"
    g = GraphemeSnapper(t)
    for i in range(2, len(cluster) + 1):  # strictly inside the cluster
        assert g.forward(i) == 1 + len(cluster)
        assert g.backward(i) == 1
    assert g.forward(1) == 1 and g.backward(1 + len(cluster)) == 1 + len(cluster)


def test_span_inside_one_cluster_widens_to_it() -> None:
    g = GraphemeSnapper("a" + E_ACUTE)  # cluster is [1, 3)
    assert g.snap(2, 3) == (1, 3)  # end == len(text): last cluster
    assert g.snap(1, 2) == (1, 3)


def test_text_ending_mid_cluster() -> None:
    g = GraphemeSnapper(KA_HASANTA)
    assert g.snap(0, 1) == (0, 2)
    assert g.snap(1, 2) == (0, 2)
    assert g.forward(1) == 2


def test_forward_backward_at_limits() -> None:
    for t in ("", "abc", SAMPLE):
        g = GraphemeSnapper(t)
        assert g.forward(0) == 0 and g.backward(0) == 0
        assert g.forward(len(t)) == len(t) and g.backward(len(t)) == len(t)
        assert g.forward(-3) == 0 and g.forward(len(t) + 3) == len(t)


def test_sample_forward_backward_match_pinned_ends() -> None:
    g = GraphemeSnapper(SAMPLE)
    bounds = [0, *SAMPLE_CLUSTER_ENDS]
    for i in range(len(SAMPLE) + 1):
        assert g.forward(i) == min(b for b in bounds if b >= i)
        assert g.backward(i) == max(b for b in bounds if b <= i)


@pytest.mark.parametrize("seed", range(5))
def test_ascii_fast_path_agrees_with_full_path(seed: int) -> None:
    rng = random.Random(seed)
    t = "".join(rng.choice("abc XYZ.\n\t\x00~") for _ in range(60))
    fast = GraphemeSnapper(t)
    assert fast._trivial
    slow = GraphemeSnapper(t)
    slow._trivial = False  # force the \X path
    slow._bounds = [0] + [m.end() for m in regex.finditer(r"\X", t)]
    for i in range(-1, len(t) + 2):
        assert fast.forward(i) == slow.forward(i)
        assert fast.backward(i) == slow.backward(i)


def test_crlf_text_takes_the_full_path() -> None:
    t = "ab\r\ncd"
    g = GraphemeSnapper(t)
    assert not g._trivial
    assert g.forward(3) == 4


def _fixed(text: str, n: int, overlap: int):  # type: ignore[no-untyped-def]
    return chunk_fixed(
        document_id=DocumentId(uuid.uuid4()),
        text=text,
        sections=[Section(heading_path=(), start=0, end=len(text))],
        tokens=[(i, i + 1) for i in range(len(text))],
        config=FixedChunkerConfig(chunk_tokens=n, overlap_tokens=overlap),
    )


def test_chunk_fixed_overlap_start_mid_cluster_snaps_forward() -> None:
    # text "ae\u0301b", codepoint tokens, window 3 / overlap 1: window 2 starts at token 2
    # (the acute, mid-cluster) and snaps forward to 3. Chunks: [0,3) "a e\u0301", [3,4) "b".
    chunks = _fixed("a" + E_ACUTE + "b", 3, 1)
    assert [(c.start, c.end) for c in chunks] == [(0, 3), (3, 4)]
    assert [c.text for c in chunks] == ["a" + E_ACUTE, "b"]


def test_chunk_fixed_skips_window_inside_one_cluster() -> None:
    # window 1 / overlap 0: windows (0,1), (1,2)->(1,3), (2,3)->(1,3) duplicate, (3,4).
    chunks = _fixed("a" + E_ACUTE + "b", 1, 0)
    assert [(c.start, c.end) for c in chunks] == [(0, 1), (1, 3), (3, 4)]
    assert [c.ord for c in chunks] == [0, 1, 2]
