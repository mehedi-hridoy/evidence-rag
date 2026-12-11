"""Hand-computed cases for EVAL-5 / EVAL-6 retrieval metrics."""

import pytest

from evidencerag.core.evaluation.retrieval_metrics import (
    RetrievedChunk,
    budget_fill,
    coverage,
    hit_at_budget,
    mrr_at_k,
    recall_at_budget,
    select_within_budget,
)
from evidencerag.domain.evidence import EvidenceSpan
from evidencerag.domain.ids import DocumentId

D1 = DocumentId("d1")
D2 = DocumentId("d2")


def ch(start: int, end: int, tokens: int = 10, doc: DocumentId = D1) -> RetrievedChunk:
    return RetrievedChunk(document_id=doc, start=start, end=end, token_count=tokens)


def sp(start: int, end: int, doc: DocumentId = D1) -> EvidenceSpan:
    return EvidenceSpan(document_id=doc, start=start, end=end)


@pytest.mark.parametrize(
    ("span", "chunks", "expected"),
    [
        (sp(100, 200), [], 0.0),
        (sp(100, 200), [ch(0, 100)], 0.0),  # touching, no overlap
        (sp(100, 200), [ch(200, 300)], 0.0),
        (sp(100, 200), [ch(50, 150)], 0.5),  # 50/100
        (sp(100, 200), [ch(0, 1000)], 1.0),
        (sp(100, 200), [ch(120, 130)], 0.1),
        (sp(100, 200), [ch(50, 130), ch(120, 160)], 0.6),  # union 100..160
        (sp(100, 200), [ch(100, 140), ch(160, 200)], 0.8),  # gap 140..160
        (sp(100, 200), [ch(90, 150), ch(110, 140)], 0.5),  # nested
        (sp(100, 200), [ch(0, 1000, doc=D2)], 0.0),  # other document
        (sp(100, 200), [ch(100, 150), ch(100, 150)], 0.5),  # duplicates not double counted
    ],
)
def test_coverage(span: EvidenceSpan, chunks: list[RetrievedChunk], expected: float) -> None:
    assert coverage(span, chunks) == pytest.approx(expected)


def test_select_budget_boundary() -> None:
    chunks = [ch(0, 10, 100), ch(10, 20, 100), ch(20, 30, 100)]
    assert select_within_budget(chunks, 200) == chunks[:2]  # exactly B fits
    assert select_within_budget(chunks, 199) == chunks[:1]
    assert select_within_budget(chunks, 99) == []
    assert select_within_budget(chunks, 10_000) == chunks
    assert select_within_budget([], 100) == []


def test_select_stops_at_first_overflow_without_skipping() -> None:
    chunks = [ch(0, 10, 60), ch(10, 20, 60), ch(20, 30, 10)]
    # 60 fits; 60 more would be 120 > 100 -> stop, the 10-token chunk is not taken.
    assert select_within_budget(chunks, 100) == chunks[:1]


def test_budget_fill() -> None:
    chunks = [ch(0, 10, 60), ch(10, 20, 30), ch(20, 30, 50)]
    assert budget_fill(chunks, 100) == pytest.approx(0.9)  # 60+30
    assert budget_fill(chunks, 140) == pytest.approx(1.0)  # 140/140
    assert budget_fill([], 100) == 0.0
    assert budget_fill([ch(0, 10, 500)], 100) == 0.0  # first chunk alone too big


def test_recall_hand_example() -> None:
    # Spans: A=[0,100), B=[200,300), C=[400,500). Budget 25 -> first two chunks.
    # chunk1 [0,60) covers A 0.6; chunk2 [250,300) covers B 0.5; chunk3 would cover C.
    spans = [sp(0, 100), sp(200, 300), sp(400, 500)]
    chunks = [ch(0, 60, 10), ch(250, 300, 10), ch(400, 500, 10)]
    assert recall_at_budget(spans, chunks, budget=25, theta=0.5) == pytest.approx(2 / 3)
    assert recall_at_budget(spans, chunks, budget=25, theta=0.7) == pytest.approx(0.0)
    assert recall_at_budget(spans, chunks, budget=25, theta=0.3) == pytest.approx(2 / 3)
    assert recall_at_budget(spans, chunks, budget=30, theta=0.5) == pytest.approx(1.0)
    assert recall_at_budget(spans, chunks, budget=9, theta=0.5) == 0.0


def test_recall_theta_is_inclusive() -> None:
    assert recall_at_budget([sp(0, 100)], [ch(0, 50)], 100, 0.5) == 1.0
    assert recall_at_budget([sp(0, 100)], [ch(0, 49)], 100, 0.5) == 0.0


def test_recall_coverage_from_overlapping_chunks_is_union() -> None:
    # [0,30)+[20,60) union = 60 chars of 100 -> 0.6 >= 0.5
    assert recall_at_budget([sp(0, 100)], [ch(0, 30), ch(20, 60)], 100, 0.5) == 1.0
    # duplicates must not push 40% over the threshold
    assert recall_at_budget([sp(0, 100)], [ch(0, 40), ch(0, 40)], 100, 0.5) == 0.0


def test_overlapping_gold_spans_scored_independently() -> None:
    spans = [sp(0, 100), sp(50, 150)]
    # chunk [50,100) covers 0.5 of first, 0.5 of second
    assert recall_at_budget(spans, [ch(50, 100)], 100, 0.5) == 1.0
    assert recall_at_budget(spans, [ch(50, 100)], 100, 0.6) == 0.0


def test_empty_retrieval() -> None:
    assert recall_at_budget([sp(0, 10)], [], 100) == 0.0
    assert hit_at_budget([sp(0, 10)], [], 100) == 0.0
    assert mrr_at_k([sp(0, 10)], []) == 0.0


def test_no_gold_spans_raises() -> None:
    with pytest.raises(ValueError, match="gold spans"):
        recall_at_budget([], [ch(0, 10)])
    with pytest.raises(ValueError, match="gold spans"):
        hit_at_budget([], [ch(0, 10)])
    with pytest.raises(ValueError, match="gold spans"):
        mrr_at_k([], [ch(0, 10)])


def test_hit_at_budget() -> None:
    spans = [sp(0, 100), sp(500, 600)]
    chunks = [ch(0, 10, 50), ch(0, 100, 50), ch(500, 600, 50)]
    # budget 50: only the 10%-coverage chunk -> no hit
    assert hit_at_budget(spans, chunks, 50) == 0.0
    # budget 100: second chunk covers span 1 fully -> hit
    assert hit_at_budget(spans, chunks, 100) == 1.0
    # one of two spans covered: Hit is 1 while Recall is 0.5
    assert recall_at_budget(spans, chunks, 100) == 0.5


def test_mrr_hand_example() -> None:
    spans = [sp(0, 100)]
    chunks = [ch(500, 600), ch(900, 950), ch(0, 60), ch(0, 100)]
    assert mrr_at_k(spans, chunks, k=10) == pytest.approx(1 / 3)
    assert mrr_at_k(spans, chunks, k=2) == 0.0  # first cover is beyond k
    assert mrr_at_k(spans, chunks, k=3) == pytest.approx(1 / 3)
    assert mrr_at_k(spans, chunks, k=10, theta=0.7) == pytest.approx(1 / 4)


def test_mrr_uses_single_chunk_coverage_and_ignores_budget() -> None:
    spans = [sp(0, 100)]
    # two 40% chunks together cover 80%, but neither alone reaches 0.5
    assert mrr_at_k(spans, [ch(0, 40, 5000), ch(40, 80, 5000)]) == 0.0
    # first chunk is far over any budget; MRR still counts it
    assert mrr_at_k(spans, [ch(0, 100, 5000)]) == 1.0


def test_mrr_any_span_and_cap_at_ten() -> None:
    spans = [sp(0, 100), sp(1000, 1100)]
    chunks = [ch(5000 + i * 10, 5010 + i * 10) for i in range(9)] + [ch(1000, 1100)]
    assert mrr_at_k(spans, chunks) == pytest.approx(1 / 10)
    assert mrr_at_k(spans, [*chunks[:9], ch(7000, 7010), ch(1000, 1100)]) == 0.0


@pytest.mark.parametrize("theta", [0.0, -0.1, 1.1])
def test_bad_theta(theta: float) -> None:
    with pytest.raises(ValueError, match="theta"):
        recall_at_budget([sp(0, 10)], [ch(0, 10)], 100, theta)
    with pytest.raises(ValueError, match="theta"):
        mrr_at_k([sp(0, 10)], [ch(0, 10)], 10, theta)


def test_bad_budget_and_k() -> None:
    with pytest.raises(ValueError, match="budget"):
        select_within_budget([], 0)
    with pytest.raises(ValueError, match="k must"):
        mrr_at_k([sp(0, 10)], [], k=0)


def test_retrieved_chunk_validation() -> None:
    with pytest.raises(ValueError):
        RetrievedChunk(document_id=D1, start=5, end=5, token_count=1)
    with pytest.raises(ValueError):
        RetrievedChunk(document_id=D1, start=0, end=5, token_count=0)


def test_hand_example_mixed_docs_and_budgets() -> None:
    # Tech-lead hand computation. Span [100,200) in d1.
    # Ranks: d2 [0,1000) 300t | d1 [150,260) 400t | d1 [80,130) 200t | d1 [120,200) 50t
    spans = [sp(100, 200)]
    chunks = (ch(0, 1000, 300, D2), ch(150, 260, 400), ch(80, 130, 200), ch(120, 200, 50))
    assert recall_at_budget(spans, chunks, 1000, 0.5) == 1.0  # union [100,200)
    assert recall_at_budget(spans, chunks, 900, 0.7) == 1.0  # [100,130)+[150,200) = 0.8
    assert recall_at_budget(spans, chunks, 900, 0.9) == 0.0
    assert recall_at_budget(spans, chunks, 899, 0.7) == 0.0  # first two only: 0.5
    assert budget_fill(chunks, 899) == pytest.approx(700 / 899)
    assert mrr_at_k(spans, chunks) == pytest.approx(1 / 2)
    assert mrr_at_k(spans, chunks, theta=0.7) == pytest.approx(1 / 4)


def test_metric_version_exposed() -> None:
    # #46 AC "pure functions with a metric_version"; ADR-0028 §7 keys metric_values on it.
    from evidencerag.core.evaluation import retrieval_metrics

    version = getattr(retrieval_metrics, "METRIC_VERSION", None)
    assert isinstance(version, int)
    assert version >= 1


def test_select_within_budget_is_generic() -> None:
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class Stored:
        token_count: int

    items = [Stored(60), Stored(30), Stored(50)]
    assert select_within_budget(items, 100) == items[:2]
