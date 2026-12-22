"""Variance mode helpers (EVAL-14, #140): seeded question sampling and the per-metric summary.

Pure: no I/O. Core-list logic written by an agent under the 2026-12-12 waiver.
"""

import hashlib
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass


def sample_ids(ids: Iterable[str], k: int, seed: int) -> list[str]:
    """K ids chosen by seeded hash rank. Independent of input order, stable across reruns
    and Python versions (sha256, not ``hash``/``random``). Returns them sorted.

    ``k`` larger than the population selects everything; ``k < 1`` raises ValueError.
    """
    if k < 1:
        raise ValueError("sample size must be >= 1")
    unique = sorted(set(ids))
    ranked = sorted(
        unique, key=lambda i: (hashlib.sha256(f"variance|{seed}|{i}".encode()).digest(), i)
    )
    return sorted(ranked[:k])


def repeat_namespace_suffix(tag: str, i: int) -> str:
    """The cache-namespace suffix of repeat ``i`` (appended to the provider namespace)."""
    return f"variance:{tag}:{i}"


@dataclass(frozen=True, slots=True)
class VarianceStat:
    mean: float
    sd: float | None  # sample sd (n - 1); None when n == 1
    min: float
    max: float
    n: int


def variance_summary(per_repeat: Sequence[Mapping[str, float]]) -> dict[str, VarianceStat]:
    """Per metric: mean, sample sd, min, max and n across the repeats that report it."""
    values: dict[str, list[float]] = {}
    for repeat in per_repeat:
        for metric, v in repeat.items():
            if not math.isnan(v):
                values.setdefault(metric, []).append(v)
    out: dict[str, VarianceStat] = {}
    for metric in sorted(values):
        vs = values[metric]
        n = len(vs)
        mean = math.fsum(vs) / n
        sd = None if n == 1 else math.sqrt(math.fsum((v - mean) ** 2 for v in vs) / (n - 1))
        out[metric] = VarianceStat(mean=mean, sd=sd, min=min(vs), max=max(vs), n=n)
    return out
