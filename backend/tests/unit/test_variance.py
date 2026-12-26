"""#140: pure variance helpers."""

import math

import pytest

from evidencerag.core.evaluation.variance import (
    repeat_namespace_suffix,
    sample_ids,
    variance_summary,
)

IDS = [f"q-{i:03d}" for i in range(20)]


def test_sample_is_stable_order_independent_and_seeded() -> None:
    a = sample_ids(IDS, 5, seed=7)
    assert a == sample_ids(list(reversed(IDS)), 5, seed=7)
    assert a == sorted(a) and len(set(a)) == 5 and set(a) <= set(IDS)
    assert a != sample_ids(IDS, 5, seed=8)


def test_sample_edges() -> None:
    assert sample_ids(IDS, 99, seed=1) == IDS
    with pytest.raises(ValueError):
        sample_ids(IDS, 0, seed=1)


def test_namespace_suffix_distinct_per_repeat() -> None:
    assert [repeat_namespace_suffix("t", i) for i in range(3)] == [
        "variance:t:0",
        "variance:t:1",
        "variance:t:2",
    ]


def test_summary_math() -> None:
    # values 1,2,3,4: mean 2.5; sample var = (2.25+0.25+0.25+2.25)/3 = 5/3
    s = variance_summary([{"m": 1.0}, {"m": 2.0}, {"m": 3.0}, {"m": 4.0, "x": 9.0}])
    m = s["m"]
    assert (m.mean, m.min, m.max, m.n) == (2.5, 1.0, 4.0, 4)
    assert m.sd == pytest.approx(math.sqrt(5 / 3))
    assert s["x"].sd is None and s["x"].n == 1
