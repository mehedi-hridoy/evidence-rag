"""Stratified means of per-question metric values (ADR-0040 §11, #152). Pure.

Agent-written core (user waiver of PRD §3 rule 3, 2026-12-12). The unit is the question,
never the hit: each item is one question, in one cell per stratification.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

MetricKey = tuple[str, str]  # (metric, params_hash)


@dataclass(frozen=True, slots=True, kw_only=True)
class StratumItem:
    """One run item. ``values`` is empty unless the item is done."""

    query_language: str | None
    register: str | None
    evidence_language: str | None
    values: Mapping[MetricKey, float | None]


@dataclass(frozen=True, slots=True, kw_only=True)
class Cell:
    key: tuple[str, ...]
    n_questions: int  # items in the cell, any status
    stats: dict[MetricKey, tuple[float | None, int]]  # (mean, n) with n = non-null values


def has_strata(items: Sequence[StratumItem]) -> bool:
    """True if any item carries a query language or a register (v1 golden and pre-0010 runs
    have neither, so they get no splits)."""
    return any(i.query_language is not None or i.register is not None for i in items)


def ordered_keys(
    grid: Sequence[tuple[str, ...]], seen: Iterable[tuple[str, ...]]
) -> list[tuple[str, ...]]:
    """The full ``grid`` in its given order, then keys in ``seen`` outside it, sorted."""
    in_grid = set(grid)
    return [*grid, *sorted({k for k in seen if k not in in_grid})]


def stratify(
    items: Sequence[StratumItem],
    key: Callable[[StratumItem], tuple[str, ...] | None],
    grid: Sequence[tuple[str, ...]],
    metrics: Sequence[MetricKey],
) -> list[Cell]:
    """Group ``items`` by ``key`` and average each metric.

    Items whose key is None are left out. The result is the full ``grid`` in its given order
    (empty cells have ``n_questions`` 0 and ``(None, 0)`` stats), then keys seen outside the
    grid, sorted. The mean of a metric is over items with a non-null value; a metric with
    none has ``(None, 0)``.
    """
    buckets: dict[tuple[str, ...], list[StratumItem]] = defaultdict(list)
    for item in items:
        k = key(item)
        if k is not None:
            buckets[k].append(item)
    cells = []
    for k in ordered_keys(grid, buckets):
        members = buckets.get(k, [])
        stats: dict[MetricKey, tuple[float | None, int]] = {}
        for m in metrics:
            got = [v for i in members if (v := i.values.get(m)) is not None]
            stats[m] = (sum(got) / len(got) if got else None, len(got))
        cells.append(Cell(key=k, n_questions=len(members), stats=stats))
    return cells
