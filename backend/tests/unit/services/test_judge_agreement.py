"""Judge validation report: labels CSV, trust rule, labeller shown (EVAL-8)."""

from uuid import UUID

import pytest

from evidencerag.services import judge_agreement as ja
from evidencerag.services.errors import InvalidInput

T1, T2, T3 = (UUID(int=i) for i in (1, 2, 3))


def test_parse_labels_numbers_and_words() -> None:
    text = f"trace_id,label\n{T1},1\n{T2}, Partial \n{T3},0.0\n"
    assert ja.parse_labels_csv(text, "correctness") == [(T1, 1.0), (T2, 0.5), (T3, 0.0)]
    assert ja.parse_labels_csv(f"trace_id,label\n{T1},faithful\n{T2},0", "faithfulness") == [
        (T1, 1.0),
        (T2, 0.0),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "",  # no header
        f"id,label\n{T1},1",  # wrong columns
        "trace_id,label\n",  # no rows
        "trace_id,label\nnot-a-uuid,1",
        f"trace_id,label\n{T1},maybe",
        f"trace_id,label\n{T1},0.7",  # not a level
        f"trace_id,label\n{T1},1\n{T1},0",  # duplicate
    ],
)
def test_parse_labels_rejects_bad_input(text: str) -> None:
    with pytest.raises(InvalidInput):
        ja.parse_labels_csv(text, "correctness")


def test_faithfulness_has_no_partial_level() -> None:
    with pytest.raises(InvalidInput):
        ja.parse_labels_csv(f"trace_id,label\n{T1},0.5", "faithfulness")


def test_report_trusted_at_or_above_point_six() -> None:
    # Wikipedia example 1 scaled to a binary faithfulness label: kappa 0.4 -> untrusted.
    human = [1.0] * 25 + [0.0] * 25
    judge = [1.0] * 20 + [0.0] * 5 + [1.0] * 10 + [0.0] * 15
    r = ja.build_report(
        metric="faithfulness",
        judge_model="erag-gemma4-e4b-q4km",
        labeller="human",
        human=human,
        judge=judge,
        n_labels=50,
        resamples=200,
    )
    assert r.primary.kappa == pytest.approx(0.4) and not r.trusted
    assert r.secondary == () and r.n == 50 and r.labeller == "human"
    assert "UNTRUSTED" in ja.format_report(r)

    good = ja.build_report(
        metric="faithfulness",
        judge_model="m",
        labeller="human",
        human=[1.0] * 30 + [0.0] * 30,
        judge=[1.0] * 28 + [0.0] * 2 + [0.0] * 29 + [1.0],
        n_labels=60,
        resamples=200,
    )
    # po = 57/60 = 0.95, pe = 0.5, kappa = 0.9
    assert good.primary.kappa == pytest.approx(0.9) and good.trusted
    text = ja.format_report(good)
    assert "trusted" in text and "UNTRUSTED" not in text and "warning" not in text


def test_correctness_gates_on_unweighted_kappa_and_shows_weighted_ones() -> None:
    # Hand-worked in test_agreement: unweighted 0.608, linear 5/7, quadratic 22/27.
    cells = {(0.0, 0.0): 4, (0.0, 0.5): 1, (0.5, 0.0): 1, (0.5, 0.5): 3, (0.5, 1.0): 1}
    cells |= {(1.0, 0.5): 2, (1.0, 1.0): 8}
    human = [x for (x, _), c in cells.items() for _ in range(c)]
    judge = [y for (_, y), c in cells.items() for _ in range(c)]
    kw = dict(metric="correctness", judge_model="m", human=human, judge=judge, n_labels=22)
    r = ja.build_report(labeller="human", resamples=200, **kw)  # type: ignore[arg-type]
    assert r.primary.weights == "none" and r.primary.kappa == pytest.approx(0.3875 / 0.6375)
    assert [x.weights for x in r.secondary] == ["linear", "quadratic"]
    assert r.secondary[0].kappa == pytest.approx(5 / 7)
    assert r.secondary[1].kappa == pytest.approx(22 / 27)
    assert r.trusted and r.verdict == "trusted" and r.unjudged == 2
    text = ja.format_report(r)
    assert "linear-weighted kappa (not gated)" in text and "quadratic-weighted" in text


def test_weighting_cannot_rescue_an_untrusted_judge() -> None:
    # Confusion rows (human) x cols (judge): [[10,0,0],[0,0,10],[0,0,10]], n = 30.
    # po = 20/30, pe = (10*10 + 10*0 + 10*20)/900 = 1/3, kappa = (1/3)/(2/3) = 0.5.
    # Linear: sum w*o = 0.5*10 = 5; sum w*e = 6.667 + 5 + 3.333 = 15; kappa = 1 - 5/15 = 2/3.
    human = [0.0] * 10 + [0.5] * 10 + [1.0] * 10
    judge = [0.0] * 10 + [1.0] * 20
    r = ja.build_report(
        metric="correctness",
        judge_model="m",
        labeller="human",
        human=human,
        judge=judge,
        n_labels=30,
        resamples=100,
    )
    assert r.primary.kappa == pytest.approx(0.5)
    assert (
        r.secondary[0].kappa == pytest.approx(2 / 3) and not r.trusted and r.verdict == "UNTRUSTED"
    )
    assert ja.exit_code(r) == 3


def test_agent_labeller_and_small_n_are_flagged() -> None:
    r = ja.build_report(
        metric="faithfulness",
        judge_model="m",
        labeller="agent",
        human=[1.0, 0.0, 1.0, 0.0],
        judge=[1.0, 0.0, 1.0, 0.0],
        n_labels=5,
        resamples=100,
    )
    text = ja.format_report(r)
    assert (
        r.verdict == "PROVISIONAL"
        and ja.exit_code(r) == 4
        and "trusted" not in text.lower().replace("untrusted", "")
    )
    assert "labeller:   agent" in text
    assert "agent-made" in text and "below the 60" in text and "no usable judge value" in text


def test_bad_labeller_and_empty_pairs() -> None:
    with pytest.raises(InvalidInput):
        ja.build_report(
            metric="faithfulness",
            judge_model="m",
            labeller="robot",  # type: ignore[arg-type]
            human=[1.0],
            judge=[1.0],
            n_labels=1,
        )
    with pytest.raises(InvalidInput, match="run the judge"):
        ja.build_report(
            metric="faithfulness",
            judge_model="m",
            labeller="human",
            human=[],
            judge=[],
            n_labels=3,
        )


def test_undefined_resamples_are_printed_and_json_has_no_nan() -> None:
    import json

    human = [1.0] + [0.0] * 9
    r = ja.build_report(
        metric="faithfulness",
        judge_model="m",
        labeller="human",
        human=human,
        judge=human,
        n_labels=10,
        resamples=500,
    )
    assert r.primary.undefined_resamples > 0 and "undefined resamples dropped" in ja.format_report(
        r
    )
    const = ja.build_report(
        metric="faithfulness",
        judge_model="m",
        labeller="human",
        human=[1.0] * 4,
        judge=[1.0] * 4,
        n_labels=4,
        resamples=50,
    )  # both raters constant: kappa undefined
    doc = json.loads(json.dumps(ja.report_json(const), allow_nan=False))
    assert doc["primary"]["kappa"] is None and doc["verdict"] == "UNTRUSTED"
    assert ja.exit_code(const) == 3
