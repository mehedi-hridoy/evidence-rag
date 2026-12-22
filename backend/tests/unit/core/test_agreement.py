"""Cohen's kappa and its bootstrap CI against hand-worked textbook values (EVAL-8).

Wikipedia example 1 (two readers, 50 proposals): yes/yes 20, A yes/B no 5, A no/B yes 10,
no/no 15. po = 35/50 = 0.7; A says yes 25/50 = 0.5, B says yes 30/50 = 0.6;
pe = 0.5*0.6 + 0.5*0.4 = 0.5; kappa = (0.7 - 0.5) / (1 - 0.5) = 0.4.

Example 2: 45, 15 / 25, 15 (n = 100). po = 0.6; A yes 60/100, B yes 70/100;
pe = 0.6*0.7 + 0.4*0.3 = 0.54; kappa = 0.06 / 0.46 = 3/23 = 0.13043.

Three ordered levels (0, 0.5, 1), n = 20, rows = rater A, columns = rater B:
    o = [[4, 1, 0],
         [1, 3, 1],
         [0, 2, 8]]       row sums 5, 5, 10; column sums 5, 6, 9
expected e_ij = row_i * col_j / 20:
    [[1.25, 1.5, 2.25], [1.25, 1.5, 2.25], [2.5, 3.0, 4.5]]
unweighted: po = 15/20 = 0.75; pe = (25 + 30 + 90)/400 = 0.3625; kappa = 0.3875/0.6375 = 0.60784
linear weights |i-j|/2 (0.5 adjacent, 1 extreme):
    sum w*o = 0.5*(1+1+1+2) = 2.5
    sum w*e = 0.5*(1.5+1.25+2.25+3.0) + 1*(2.25+2.5) = 4 + 4.75 = 8.75
    kappa = 1 - 2.5/8.75 = 5/7 = 0.714286
quadratic weights (0.25 adjacent, 1 extreme):
    sum w*o = 0.25*5 = 1.25; sum w*e = 0.25*8.0 + 4.75 = 6.75; kappa = 1 - 1.25/6.75 = 22/27
"""

import math

import pytest

from evidencerag.core.evaluation import agreement as ag


def expand(cells: dict[tuple[object, object], int]) -> tuple[list[object], list[object]]:
    a: list[object] = []
    b: list[object] = []
    for (x, y), count in cells.items():
        a += [x] * count
        b += [y] * count
    return a, b


EX1 = expand({("y", "y"): 20, ("y", "n"): 5, ("n", "y"): 10, ("n", "n"): 15})
EX2 = expand({("y", "y"): 45, ("y", "n"): 15, ("n", "y"): 25, ("n", "n"): 15})
LEVELS = (0.0, 0.5, 1.0)
EX3 = expand(
    {
        (0.0, 0.0): 4,
        (0.0, 0.5): 1,
        (0.5, 0.0): 1,
        (0.5, 0.5): 3,
        (0.5, 1.0): 1,
        (1.0, 0.5): 2,
        (1.0, 1.0): 8,
    }
)


def test_textbook_unweighted_kappa() -> None:
    assert ag.cohen_kappa(*EX1) == pytest.approx(0.4)
    assert ag.cohen_kappa(*EX2) == pytest.approx(3 / 23)


def test_three_level_unweighted_and_weighted() -> None:
    a, b = EX3
    assert ag.cohen_kappa(a, b, categories=LEVELS) == pytest.approx(0.3875 / 0.6375)
    assert ag.cohen_kappa(a, b, categories=LEVELS, weights="linear") == pytest.approx(5 / 7)
    assert ag.cohen_kappa(a, b, categories=LEVELS, weights="quadratic") == pytest.approx(22 / 27)


def test_weighted_kappa_penalises_far_disagreement_more() -> None:
    truth = [0.0, 0.5, 1.0] * 4
    near = [0.5, 1.0, 1.0, 0.0, 0.5, 1.0, 0.0, 0.5, 1.0, 0.0, 0.5, 1.0]  # off by one level
    far = [1.0, 0.5, 0.0] * 4  # swaps the extremes
    k_near = ag.cohen_kappa(truth, near, categories=LEVELS, weights="linear")
    k_far = ag.cohen_kappa(truth, far, categories=LEVELS, weights="linear")
    assert k_near > k_far


def test_perfect_chance_and_worse_than_chance() -> None:
    x = ["y", "n", "y", "n"]
    assert ag.cohen_kappa(x, x) == 1.0
    assert ag.cohen_kappa(x, ["n", "y", "n", "y"]) == pytest.approx(-1.0)
    # B always says yes: pe = 0.5 * 1 + 0.5 * 0 = 0.5, po = 0.5, kappa = 0
    assert ag.cohen_kappa(x, ["y"] * 4) == pytest.approx(0.0)


def test_undefined_when_both_raters_are_constant_and_equal() -> None:
    assert math.isnan(ag.cohen_kappa(["y"] * 5, ["y"] * 5))


def test_symmetric() -> None:
    a, b = EX3
    assert ag.cohen_kappa(a, b, categories=LEVELS, weights="linear") == pytest.approx(
        ag.cohen_kappa(b, a, categories=LEVELS, weights="linear")
    )


def test_input_validation() -> None:
    with pytest.raises(ValueError, match="same length"):
        ag.cohen_kappa([1], [1, 2])
    with pytest.raises(ValueError, match="zero"):
        ag.cohen_kappa([], [])
    with pytest.raises(ValueError, match="not in the categories"):
        ag.cohen_kappa([0.0], [2.0], categories=LEVELS)
    with pytest.raises(ValueError, match="distinct"):
        ag.cohen_kappa([0.0], [0.0], categories=(0.0, 0.0))
    with pytest.raises(ValueError, match="resamples"):
        ag.kappa_with_ci([0.0], [0.0], resamples=0)


def test_bootstrap_is_deterministic_and_brackets_the_estimate() -> None:
    r1 = ag.kappa_with_ci(*EX1, resamples=2000, seed=7)
    r2 = ag.kappa_with_ci(*EX1, resamples=2000, seed=7)
    assert r1 == r2
    assert r1.kappa == pytest.approx(0.4) and r1.n == 50
    assert r1.low < 0.4 < r1.high
    # The 95% interval of kappa = 0.4 at n = 50 is wide but well inside (-1, 1).
    assert -0.1 < r1.low < 0.3 and 0.5 < r1.high < 0.9
    assert r1.confidence == 0.95 and r1.resamples == 2000 and r1.undefined_resamples == 0
    assert ag.kappa_with_ci(*EX1, resamples=2000, seed=8) != r1


def test_bootstrap_of_perfect_agreement_is_degenerate_at_one() -> None:
    x = ["y", "n"] * 10
    r = ag.kappa_with_ci(x, x, resamples=500)
    # A resample that draws only one class has an undefined kappa and is dropped; the rest are 1.
    assert (r.kappa, r.low, r.high) == (1.0, 1.0, 1.0)


def test_bootstrap_counts_undefined_resamples() -> None:
    a = ["y"] + ["n"] * 9
    b = ["y"] + ["n"] * 9
    r = ag.kappa_with_ci(a, b, resamples=2000, seed=1)
    # P(no "y" drawn in 10 draws) = 0.9**10 = 0.35, so about 700 of 2000 resamples are undefined.
    assert 500 < r.undefined_resamples < 900


def test_trust_rule() -> None:
    assert ag.is_trusted(0.6) and ag.is_trusted(0.9)
    assert not ag.is_trusted(0.5999) and not ag.is_trusted(math.nan)
