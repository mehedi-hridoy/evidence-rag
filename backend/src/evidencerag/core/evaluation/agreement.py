"""Inter-rater agreement for judge validation (PRD EVAL-8): Cohen's kappa and a bootstrap CI.

CORE LOGIC (statistics): written by the agent under the 2026-12-12 waiver; the user may take it
over.

Kappa is ``1 - sum(w * observed) / sum(w * expected)`` over the ``K x K`` confusion matrix of two
raters, where ``expected[i][j] = row_i * col_j / n`` and ``w`` are disagreement weights: ``none``
(0 on the diagonal, 1 elsewhere, the classic kappa), ``linear`` (``|i-j|/(K-1)``) or ``quadratic``
(its square) for ordered categories such as correctness 0 < 0.5 < 1. Pure; resampling uses
NumPy's frozen legacy ``RandomState`` like ``stats.py``.
"""

from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from math import isnan, nan
from typing import Literal

import numpy as np

from evidencerag.core.evaluation.stats import CONFIDENCE, percentile_bounds

AGREEMENT_VERSION = 1
TRUST_THRESHOLD = 0.6  # EVAL-8: below it the judge is untrusted
Weights = Literal["none", "linear", "quadratic"]


@dataclass(frozen=True)
class KappaResult:
    kappa: float  # nan when undefined (both raters constant on one category)
    low: float  # percentile bootstrap bounds; nan when no resample had a defined kappa
    high: float
    n: int
    weights: Weights
    resamples: int
    seed: int
    confidence: float
    undefined_resamples: int  # resamples dropped because kappa was undefined


def _index(
    a: Sequence[Hashable], b: Sequence[Hashable], categories: Sequence[Hashable] | None
) -> tuple[np.ndarray, np.ndarray, int]:
    if len(a) != len(b):
        raise ValueError("a and b must have the same length")
    if len(a) == 0:
        raise ValueError("cannot compute kappa of zero items")
    cats = list(categories) if categories is not None else sorted(set(a) | set(b))  # type: ignore[type-var]
    if len(set(cats)) != len(cats):
        raise ValueError("categories must be distinct")
    pos = {c: i for i, c in enumerate(cats)}
    try:
        ai = np.array([pos[x] for x in a], dtype=np.int64)
        bi = np.array([pos[x] for x in b], dtype=np.int64)
    except KeyError as exc:
        raise ValueError(f"label {exc.args[0]!r} is not in the categories") from exc
    return ai, bi, len(cats)


def _disagreement(k: int, weights: Weights) -> np.ndarray:
    i = np.arange(k)
    dist = np.abs(i[:, None] - i[None, :]).astype(np.float64)
    if weights == "none":
        return (dist > 0).astype(np.float64)
    if k < 2:
        return np.zeros((k, k))
    scaled = dist / (k - 1)
    if weights == "linear":
        return scaled
    if weights == "quadratic":
        return scaled**2
    raise ValueError(f"unknown weights {weights!r}")


def _kappa(observed: np.ndarray, w: np.ndarray) -> float:
    n = observed.sum()
    expected = np.outer(observed.sum(axis=1), observed.sum(axis=0)) / n
    den = float((w * expected).sum())
    if den == 0.0:
        return nan
    return 1.0 - float((w * observed).sum()) / den


def _matrix(ai: np.ndarray, bi: np.ndarray, k: int) -> np.ndarray:
    return np.bincount(ai * k + bi, minlength=k * k).reshape(k, k).astype(np.float64)


def cohen_kappa(
    a: Sequence[Hashable],
    b: Sequence[Hashable],
    *,
    categories: Sequence[Hashable] | None = None,
    weights: Weights = "none",
) -> float:
    """Cohen's kappa of two equally long label sequences; ``nan`` when undefined (``pe == 1``).

    ``categories`` fixes the order for weighted kappa (default: sorted union). Raises
    ``ValueError`` on unequal or empty input or a label outside ``categories``.
    """
    ai, bi, k = _index(a, b, categories)
    return _kappa(_matrix(ai, bi, k), _disagreement(k, weights))


def kappa_with_ci(
    a: Sequence[Hashable],
    b: Sequence[Hashable],
    *,
    categories: Sequence[Hashable] | None = None,
    weights: Weights = "none",
    resamples: int = 10_000,
    seed: int = 0,
) -> KappaResult:
    """Kappa plus a 95% percentile bootstrap interval over resampled (a_i, b_i) pairs."""
    if resamples < 1:
        raise ValueError("resamples must be >= 1")
    ai, bi, k = _index(a, b, categories)
    w = _disagreement(k, weights)
    n = len(ai)
    point = _kappa(_matrix(ai, bi, k), w)
    idx = np.random.RandomState(seed).randint(0, n, size=(resamples, n))
    values = np.array([_kappa(_matrix(ai[r], bi[r], k), w) for r in idx], dtype=np.float64)
    defined = np.sort(values[~np.isnan(values)])
    if len(defined) == 0:
        low = high = nan
    else:
        low, high = percentile_bounds(defined)
    return KappaResult(
        kappa=point,
        low=low,
        high=high,
        n=n,
        weights=weights,
        resamples=resamples,
        seed=seed,
        confidence=CONFIDENCE,
        undefined_resamples=int(len(values) - len(defined)),
    )


def is_trusted(kappa: float) -> bool:
    """The EVAL-8 rule: kappa >= 0.6. An undefined kappa is not trusted."""
    return not isnan(kappa) and kappa >= TRUST_THRESHOLD
