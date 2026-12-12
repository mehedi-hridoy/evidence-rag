"""Comparison statistics (ADR-0036): hand-computed values; bootstrap numbers are pinned."""

import numpy as np
import pytest

from evidencerag.core.evaluation.stats import (
    STATS_VERSION,
    BootstrapInterval,
    mcnemar_exact,
    paired_bootstrap,
    verdict,
    wins_losses_ties,
)

# d = b - a = [.5, 0, 0, .5, -.25, .5, 0, .25]; sum 1.5; mean 1.5 / 8 = 0.1875
A = [0.0, 0.5, 1.0, 0.25, 0.5, 0.0, 1.0, 0.75]
B = [0.5, 0.5, 1.0, 0.75, 0.25, 0.5, 1.0, 1.0]


def test_stats_version() -> None:
    assert STATS_VERSION == 1


def test_bootstrap_pinned_and_deterministic() -> None:
    first = paired_bootstrap(A, B)
    assert first.mean_diff == 0.1875
    # Pinned from RandomState(0): indices 250 and 9749 of the sorted resample means.
    assert (first.low, first.high) == (0.0, 0.375)
    assert (first.resamples, first.seed, first.confidence) == (10_000, 0, 0.95)
    assert paired_bootstrap(A, B) == first
    assert paired_bootstrap(A, B, seed=1) != first  # seed matters


def test_bootstrap_all_zero_diffs() -> None:
    r = paired_bootstrap([0.5, 0.2, 1.0], [0.5, 0.2, 1.0])
    assert (r.mean_diff, r.low, r.high) == (0.0, 0.0, 0.0)


def test_bootstrap_single_pair_and_constant_diff() -> None:
    r = paired_bootstrap([0.25], [0.75])
    assert (r.mean_diff, r.low, r.high) == (0.5, 0.5, 0.5)
    c = paired_bootstrap([0, 0, 0, 0], [1, 1, 1, 1])  # every resample mean is 1
    assert (c.low, c.high) == (1.0, 1.0)


def test_bootstrap_matches_plain_python_loop() -> None:
    # Independent of the pinned numbers: same RandomState draws, plain-Python means.
    d = [b - a for a, b in zip(A, B, strict=True)]
    n, resamples = len(d), 1000
    idx = np.random.RandomState(7).randint(0, n, size=(resamples, n))
    means = sorted(sum(d[i] for i in row) / n for row in idx.tolist())
    j = resamples * 25 // 1000
    r = paired_bootstrap(A, B, resamples=resamples, seed=7)
    assert r.low == pytest.approx(means[j], abs=1e-12)
    assert r.high == pytest.approx(means[resamples - 1 - j], abs=1e-12)
    assert r.mean_diff == pytest.approx(sum(d) / n)


@pytest.mark.parametrize("delta", [0.25, -0.5, 0.0])
def test_bootstrap_constant_difference_collapses(delta: float) -> None:
    a = [0.1, 0.4, 0.9, 0.3, 0.6]
    r = paired_bootstrap(a, [x + delta for x in a])
    assert r.low == pytest.approx(delta) and r.high == pytest.approx(delta)


def test_bootstrap_empty_and_mismatch_raise() -> None:
    with pytest.raises(ValueError, match="zero pairs"):
        paired_bootstrap([], [])
    with pytest.raises(ValueError, match="same length"):
        paired_bootstrap([1.0], [1.0, 2.0])
    with pytest.raises(ValueError, match="resamples"):
        paired_bootstrap([1.0], [2.0], resamples=0)


def test_wins_losses_ties() -> None:
    assert wins_losses_ties(A, B) == (4, 1, 3)  # d>0: .5 .5 .5 .25; d<0: -.25; d==0: three
    assert wins_losses_ties([], []) == (0, 0, 0)
    assert wins_losses_ties([1.0, 2.0], [1.0, 2.0]) == (0, 0, 2)  # all ties
    with pytest.raises(ValueError):
        wins_losses_ties([1.0], [])


@pytest.mark.parametrize(
    ("a_only", "b_only", "p"),
    [
        (0, 0, 1.0),  # m = 0
        (0, 5, 0.0625),  # m=5: tail C(5,0)=1; 2*1/32
        (5, 0, 0.0625),  # symmetry
        (1, 3, 0.625),  # m=4: tail 1+4=5; 2*5/16
        (3, 1, 0.625),
        (2, 2, 1.0),  # m=4: tail 1+4+6=11; 22/16 -> capped at 1
        (1, 1, 1.0),  # m=2: tail 1+2=3; 6/4 -> 1
        (0, 1, 1.0),  # m=1: tail 1; 2/2
        (0, 10, 2 / 1024),
        (2, 8, 112 / 1024),  # m=10: tail 1+10+45=56; 2*56/1024
    ],
)
def test_mcnemar_exact(a_only: int, b_only: int, p: float) -> None:
    a = [True] * a_only + [False] * b_only + [True, False]  # a trailing concordant pair each
    b = [False] * a_only + [True] * b_only + [True, False]
    r = mcnemar_exact(a, b)
    assert (r.a_only, r.b_only) == (a_only, b_only)
    assert r.p_value == pytest.approx(p, abs=1e-15)


def test_mcnemar_empty_and_mismatch() -> None:
    assert mcnemar_exact([], []).p_value == 1.0
    with pytest.raises(ValueError):
        mcnemar_exact([True], [])


def _iv(low: float, high: float) -> BootstrapInterval:
    return BootstrapInterval(
        mean_diff=0.0, low=low, high=high, resamples=1, seed=0, confidence=0.95
    )


@pytest.mark.parametrize(
    ("low", "high", "expected"),
    [
        (0.01, 0.2, "b_better"),
        (-0.2, -0.01, "a_better"),
        (-0.1, 0.1, "no_detectable_difference"),
        (0.0, 0.2, "no_detectable_difference"),  # low == 0
        (-0.2, 0.0, "no_detectable_difference"),  # high == 0
        (0.0, 0.0, "no_detectable_difference"),
    ],
)
def test_verdict(low: float, high: float, expected: str) -> None:
    assert verdict(_iv(low, high)) == expected
