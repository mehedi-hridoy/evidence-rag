"""BM25 against a hand-computed 3-document corpus (ADR-0034).

d0 = "apple banana apple" (dl 3), d1 = "banana cherry" (dl 2), d2 = "cherry date elder fig" (dl 4).
N = 3, avgdl = 9/3 = 3. Defaults k1 = 1.2, b = 0.75. idf = ln(1 + (N - df + 0.5)/(df + 0.5)).
Per-document length factor k1*(1 - b + b*dl/avgdl): dl3 -> 1.2*1.0 = 1.2; dl2 -> 1.2*0.75 = 0.9;
dl4 -> 1.2*1.25 = 1.5. term = tf*2.2/(tf + factor).
* apple: df 1, idf ln(8/3). d0: tf 2 -> 4.4/3.2 = 1.375.
* banana: df 2, idf ln(1.6). d0: tf 1 -> 2.2/2.2 = 1. d1: 2.2/1.9.
* cherry: df 2, idf ln(1.6). d1: 2.2/1.9. d2: 2.2/2.5 = 0.88.
"""

import math
from uuid import UUID

import pytest

from evidencerag.core.lexical.bm25 import Bm25Index
from evidencerag.domain.ids import ChunkId


def cid(n: int) -> ChunkId:
    return ChunkId(UUID(int=n))


DOCS = [
    (cid(0), "apple banana apple"),
    (cid(1), "banana cherry"),
    (cid(2), "cherry date elder fig"),
]
IDF_APPLE = math.log(8 / 3)
IDF_2 = math.log(1.6)


@pytest.fixture
def index() -> Bm25Index:
    return Bm25Index.build(DOCS, stopwords="none")


def test_stats(index: Bm25Index) -> None:
    assert (index.n_docs, index.avgdl) == (3, 3.0)


def test_single_term_score(index: Bm25Index) -> None:
    [hit] = index.search("apple", k=10)
    assert hit.chunk_id == cid(0) and hit.rank == 1
    assert abs(hit.score - 1.375 * IDF_APPLE) < 1e-12


def test_ranking_and_scores_for_two_terms(index: Bm25Index) -> None:
    hits = index.search("cherry banana", k=10)
    # d1 has both: 2 * ln1.6 * 2.2/1.9; d2: ln1.6 * 0.88; d0: ln1.6 * 1
    want = [(cid(1), 2 * IDF_2 * 2.2 / 1.9), (cid(0), IDF_2 * 1.0), (cid(2), IDF_2 * 0.88)]
    assert [(h.chunk_id, h.rank) for h in hits] == [(c, i + 1) for i, (c, _) in enumerate(want)]
    for h, (_, s) in zip(hits, want, strict=True):
        assert abs(h.score - s) < 1e-12


def test_k_truncates_and_query_terms_are_deduplicated(index: Bm25Index) -> None:
    assert [h.chunk_id for h in index.search("banana", k=1)] == [cid(1)]
    assert index.search("apple apple", k=5)[0].score == index.search("apple", k=5)[0].score


def test_k1_and_b_effects(index: Bm25Index) -> None:
    # b = 0: no length normalisation -> term = tf*(k1+1)/(tf+k1); d0 and d1 tie on "banana"
    hits = index.search("banana", k=5, b=0.0)
    assert [h.chunk_id for h in hits] == [cid(0), cid(1)]  # tie -> input order
    assert abs(hits[0].score - IDF_2 * 2.2 / 2.2) < 1e-12 and hits[0].score == hits[1].score
    # k1 -> tiny: term ~ 1 for any tf; "apple" in d0 (tf 2) scores ~ idf
    assert abs(index.search("apple", k=1, k1=1e-9)[0].score - IDF_APPLE) < 1e-6


def test_term_in_every_doc_scores_positive_and_ties_keep_input_order() -> None:
    docs = [(cid(i), "same words") for i in range(3)]
    idx = Bm25Index.build(docs, stopwords="none")
    hits = idx.search("same", k=5)
    # df = N = 3: idf = ln(1 + 0.5/3.5) > 0; tf 1, dl = avgdl: 2.2/2.2 = 1
    assert [h.chunk_id for h in hits] == [cid(0), cid(1), cid(2)]
    assert all(abs(h.score - math.log(1 + 0.5 / 3.5)) < 1e-12 for h in hits)


def test_unknown_and_empty_queries_give_no_hits(index: Bm25Index) -> None:
    assert index.search("zebra", k=5) == []
    assert index.search("", k=5) == []
    assert index.search("...", k=5) == []


def test_stopwords_apply_to_query_and_documents() -> None:
    idx = Bm25Index.build([(cid(0), "the cat"), (cid(1), "a dog")], stopwords="english")
    assert idx.search("the", k=5) == []
    assert [h.chunk_id for h in idx.search("the cat", k=5)] == [cid(0)]


def test_empty_index() -> None:
    idx = Bm25Index.build([], stopwords="none")
    assert (idx.n_docs, idx.avgdl) == (0, 0.0)
    assert idx.search("anything", k=3) == []


@pytest.mark.parametrize(
    "kwargs", [{"k": 0}, {"k": 1, "k1": 0.0}, {"k": 1, "b": -0.1}, {"k": 1, "b": 1.1}]
)
def test_invalid_parameters(index: Bm25Index, kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        index.search("apple", **kwargs)  # type: ignore[arg-type]


def test_bangla_word_search() -> None:
    docs = [(cid(0), "ইংরেজি text only"), (cid(1), "বাংলাদেশের রাজধানী ঢাকা। এটি বড় শহর।")]
    hits = Bm25Index.build(docs, stopwords="none").search("রাজধানী", k=3)
    assert [h.chunk_id for h in hits] == [cid(1)]
