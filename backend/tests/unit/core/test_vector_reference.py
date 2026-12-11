"""Tests for the NumPy exact cosine reference (RET-1).

Expected values are derived by hand in comments.
"""

import math
import random

import numpy as np
import pytest

from evidencerag.core.retrieval.vector_reference import VectorHit, exact_cosine_top_k


def f32(rows: list[list[float]]) -> np.ndarray:
    return np.array(rows, dtype=np.float32)


# Toy matrix, query q = (1, 0). Row order is deliberately not sorted by score.
#   r0 = (0, 1)        angle 90 deg  -> cos = 0
#   r1 = (1, 1)        angle 45 deg  -> cos = sqrt(2)/2 = 0.70710678
#   r2 = (1, 0)        angle 0 deg   -> cos = 1
#   r3 = (-1, 0)       angle 180 deg -> cos = -1
#   r4 = (1, sqrt(3))  angle 60 deg  -> cos = 0.5
# Order: r2 (1), r1 (0.7071), r4 (0.5), r0 (0), r3 (-1).
TOY = f32([[0, 1], [1, 1], [1, 0], [-1, 0], [1, math.sqrt(3)]])
TOY_Q = f32([1, 0])
TOY_ORDER = [2, 1, 4, 0, 3]
TOY_SCORES = [1.0, math.sqrt(2) / 2, 0.5, 0.0, -1.0]


def test_toy_angles_ranked_by_cosine() -> None:
    hits = exact_cosine_top_k(TOY_Q, TOY, 5)
    assert [h.index for h in hits] == TOY_ORDER
    assert [h.rank for h in hits] == [1, 2, 3, 4, 5]
    assert [h.score for h in hits] == pytest.approx(TOY_SCORES, abs=1e-6)


def test_top_k_truncates() -> None:
    hits = exact_cosine_top_k(TOY_Q, TOY, 2)
    assert hits == [
        VectorHit(index=2, rank=1, score=pytest.approx(1.0, abs=1e-6)),  # type: ignore[arg-type]
        VectorHit(index=1, rank=2, score=pytest.approx(math.sqrt(2) / 2, abs=1e-6)),  # type: ignore[arg-type]
    ]


def test_unnormalised_inputs_match_normalised() -> None:
    # Scaling rows and query by positive constants must not change order or scores:
    # cos(a*u, b*v) = cos(u, v) for a, b > 0.
    scaled = TOY * np.array([[5], [0.25], [100], [3], [7]], dtype=np.float32)
    hits = exact_cosine_top_k(TOY_Q * np.float32(42), scaled, 5)
    assert [h.index for h in hits] == TOY_ORDER
    assert [h.score for h in hits] == pytest.approx(TOY_SCORES, abs=1e-6)


def test_exact_ties_lower_row_index_first() -> None:
    # q = (1, 0). r1 = (2,0), r2 = (1,0), r3 = (3,0) all normalise to exactly (1,0), so
    # cos = 1.0 exactly for all three: tie -> indices 1, 2, 3. r0 = (0,1) -> 0 comes last.
    m = f32([[0, 1], [2, 0], [1, 0], [3, 0]])
    hits = exact_cosine_top_k(f32([1, 0]), m, 4)
    assert [h.index for h in hits] == [1, 2, 3, 0]
    assert [h.rank for h in hits] == [1, 2, 3, 4]
    assert [h.score for h in hits] == pytest.approx([1.0, 1.0, 1.0, 0.0], abs=1e-6)


def test_identical_rows_tie_break_is_stable_for_top_k() -> None:
    # Five identical rows, k = 3: must be rows 0, 1, 2 (never an arbitrary subset).
    m = f32([[1, 1]] * 5)
    hits = exact_cosine_top_k(f32([1, 1]), m, 3)
    assert [h.index for h in hits] == [0, 1, 2]


def test_k_greater_than_n_returns_n_hits() -> None:
    hits = exact_cosine_top_k(TOY_Q, TOY, 99)
    assert [h.index for h in hits] == TOY_ORDER


def test_empty_matrix_returns_empty() -> None:
    assert exact_cosine_top_k(TOY_Q, np.zeros((0, 2), dtype=np.float32), 3) == []


@pytest.mark.parametrize("k", [0, -1])
def test_non_positive_k_raises(k: int) -> None:
    with pytest.raises(ValueError):
        exact_cosine_top_k(TOY_Q, TOY, k)


def test_zero_row_raises() -> None:
    with pytest.raises(ValueError):
        exact_cosine_top_k(TOY_Q, f32([[1, 0], [0, 0]]), 2)


def test_zero_query_raises() -> None:
    with pytest.raises(ValueError):
        exact_cosine_top_k(f32([0, 0]), TOY, 2)


def test_dimension_mismatch_raises() -> None:
    with pytest.raises(ValueError):
        exact_cosine_top_k(f32([1, 0, 0]), TOY, 2)


def test_scores_are_python_floats_and_inputs_not_mutated() -> None:
    q, m = TOY_Q.copy(), TOY.copy()
    hits = exact_cosine_top_k(q, m, 3)
    assert all(type(h.score) is float for h in hits)
    assert all(type(h.index) is int and type(h.rank) is int for h in hits)
    assert q.dtype == np.float32 and m.dtype == np.float32
    assert np.array_equal(q, TOY_Q) and np.array_equal(m, TOY)


def _brute_force(q: list[float], rows: list[list[float]], k: int) -> list[tuple[int, float]]:
    # Plain-Python float64 cosine: dot(q, r) / (|q| * |r|), then sort by (-score, index).
    qn = math.sqrt(sum(x * x for x in q))
    scored = []
    for i, r in enumerate(rows):
        rn = math.sqrt(sum(x * x for x in r))
        scored.append((i, sum(a * b for a, b in zip(q, r, strict=True)) / (qn * rn)))
    scored.sort(key=lambda t: (-t[1], t[0]))
    return scored[:k]


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("k", [1, 10, 60])
def test_random_matrix_matches_brute_force(seed: int, k: int) -> None:
    # 50 rows x 8 dims of seeded gaussians (n = 50, so k = 60 exercises k > n). Values are
    # rounded through float32 first so the test and the function see identical inputs.
    rng = random.Random(seed)
    rows = [[float(np.float32(rng.gauss(0, 1))) for _ in range(8)] for _ in range(50)]
    q = [float(np.float32(rng.gauss(0, 1))) for _ in range(8)]
    expected = _brute_force(q, rows, k)
    hits = exact_cosine_top_k(np.array(q, dtype=np.float32), np.array(rows, dtype=np.float32), k)
    assert [h.index for h in hits] == [i for i, _ in expected]
    assert [h.score for h in hits] == pytest.approx([s for _, s in expected], abs=1e-5)
    assert [h.rank for h in hits] == list(range(1, len(expected) + 1))


def test_many_ties_across_three_directions_use_row_index() -> None:
    # 200 rows, each a copy of one of three directions, chosen by random.Random(7).
    # q = (1, 0): (1,0) -> cos 1 (label 0), (1,1) -> 0.7071 (label 1), (0,1) -> 0 (label 2).
    # Copies of a direction are bit-identical, so scores tie exactly within a label.
    # Expected = rows sorted by (label, row index); top 50. An unstable sort fails this.
    dirs = [[1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
    rng = random.Random(7)
    label = [rng.randrange(3) for _ in range(200)]
    m = f32([dirs[lab] for lab in label])
    expected = sorted(range(200), key=lambda i: (label[i], i))[:50]
    hits = exact_cosine_top_k(f32([1, 0]), m, 50)
    assert [h.index for h in hits] == expected
    assert [h.rank for h in hits] == list(range(1, 51))


@pytest.mark.parametrize("n", [100, 3000, 5000])
def test_identical_rows_at_corpus_scale_score_bit_identically(n: int) -> None:
    # Duplicate texts share one embedding, so their rows are bit-identical and must score
    # bit-identically wherever they sit; only then does "ties -> lower row index" hold and
    # match the SQL's (distance, document_id, ord). Multithreaded BLAS gemv (a plain `@`)
    # splits rows across kernels and can give copies scores 1 ulp apart at n >= ~3000.
    rng = np.random.default_rng(0)
    v = rng.standard_normal(384).astype(np.float32)
    q = rng.standard_normal(384).astype(np.float32)
    hits = exact_cosine_top_k(q, np.tile(v, (n, 1)), n)
    assert len({h.score for h in hits}) == 1
    assert [h.index for h in hits] == list(range(n))
