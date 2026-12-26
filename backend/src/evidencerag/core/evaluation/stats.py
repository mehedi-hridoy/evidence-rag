"""Paired comparison statistics (ADR-0036): percentile bootstrap, exact McNemar, wins/losses.

Everything is a pure function of its inputs. ``d_i = b_i - a_i``: positive means B is better.
Resampling uses NumPy's frozen legacy ``RandomState`` stream so numbers never change.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import comb
from typing import Literal

import numpy as np

STATS_VERSION = 1
CONFIDENCE = 0.95
_TAIL_PER_MILLE = 25  # (1 - 0.95) / 2


@dataclass(frozen=True)
class BootstrapInterval:
    mean_diff: float
    low: float
    high: float
    resamples: int
    seed: int
    confidence: float


@dataclass(frozen=True)
class McNemar:
    a_only: int
    b_only: int
    p_value: float


def _diffs(a: Sequence[float], b: Sequence[float]) -> "np.ndarray":
    if len(a) != len(b):
        raise ValueError("a and b must have the same length")
    return np.asarray(b, dtype=np.float64) - np.asarray(a, dtype=np.float64)


def percentile_bounds(sorted_values: "np.ndarray") -> tuple[float, float]:
    """The 95% percentile interval of ascending bootstrap values: indices ``R*25//1000`` and
    ``R-1-j``. Shared by every bootstrap here so intervals are defined one way."""
    r = len(sorted_values)
    j = r * _TAIL_PER_MILLE // 1000
    return float(sorted_values[j]), float(sorted_values[r - 1 - j])


def paired_bootstrap(
    a: Sequence[float], b: Sequence[float], *, resamples: int = 10_000, seed: int = 0
) -> BootstrapInterval:
    """Percentile 95% interval of the mean of ``b - a`` (indices ``R*25//1000``, ``R-1-j``)."""
    d = _diffs(a, b)
    n = len(d)
    if n == 0:
        raise ValueError("cannot bootstrap zero pairs")
    if resamples < 1:
        raise ValueError("resamples must be >= 1")
    idx = np.random.RandomState(seed).randint(0, n, size=(resamples, n))
    means = np.sort(d[idx].mean(axis=1))
    low, high = percentile_bounds(means)
    return BootstrapInterval(
        mean_diff=float(d.mean()),
        low=low,
        high=high,
        resamples=resamples,
        seed=seed,
        confidence=CONFIDENCE,
    )


def mcnemar_exact(a: Sequence[bool], b: Sequence[bool]) -> McNemar:
    """Exact two-sided McNemar: ``p = min(1, 2 * P(Binomial(m, 1/2) <= min(a_only, b_only)))``."""
    if len(a) != len(b):
        raise ValueError("a and b must have the same length")
    a_only = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    b_only = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    m = a_only + b_only
    if m == 0:
        return McNemar(a_only=0, b_only=0, p_value=1.0)
    tail = sum(comb(m, i) for i in range(min(a_only, b_only) + 1))
    p = min(Fraction(1), Fraction(2 * tail, 2**m))
    return McNemar(a_only=a_only, b_only=b_only, p_value=float(p))


def wins_losses_ties(a: Sequence[float], b: Sequence[float]) -> tuple[int, int, int]:
    """Per question, a win is ``b > a``, a loss ``b < a``, a tie exact equality."""
    d = _diffs(a, b)
    return int((d > 0).sum()), int((d < 0).sum()), int((d == 0).sum())


def verdict(
    interval: BootstrapInterval,
) -> Literal["b_better", "a_better", "no_detectable_difference"]:
    if interval.low <= 0 <= interval.high:
        return "no_detectable_difference"
    return "b_better" if interval.low > 0 else "a_better"
