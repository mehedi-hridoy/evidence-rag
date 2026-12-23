"""build_compare_splits: threshold, verdicts, McNemar n and label mismatch (#160). Pure."""

from dataclasses import replace
from typing import Any
from uuid import uuid4

from evidencerag.adapters.storage.runs_read import StrataRow
from evidencerag.interfaces.api.schemas import CompareSplitsOut
from evidencerag.services.compare import MIN_CELL_N, build_compare_splits


def rows(n: int, *, lang: str = "en", ev: str = "en") -> list[StrataRow]:
    return [
        StrataRow(
            question_id=f"q{i:02d}",
            status="done",
            trace_id=uuid4(),
            question_language=lang,
            question_register="standard",
            evidence_language=ev,
        )
        for i in range(n)
    ]


def en_en(splits: dict[str, Any] | None) -> dict[str, Any]:
    assert splits is not None
    cells = {(c["query_language"], c["document_language"]): c for c in splits["by_language_pair"]}
    cell: dict[str, Any] = cells[("en", "en")]
    return cell


def run(
    n: int, diffs: list[float] | None = None, hit_n: int | None = None
) -> dict[str, Any] | None:
    ids = [f"q{i:02d}" for i in range(n)]
    va = dict.fromkeys(ids, 0.0)
    vb = {q: (diffs[i] if diffs else 1.0) for i, q in enumerate(ids)}
    hits = {q: (False, True) for q in ids[: n if hit_n is None else hit_n]}
    return build_compare_splits(rows(n), rows(n), ids, va, vb, hits)


def test_nine_is_skipped_ten_is_compared() -> None:
    nine = en_en(run(MIN_CELL_N - 1))
    # n=9 with all wins would give a degenerate [1, 1] interval; it is not reported
    assert (nine["n"], nine["status"], nine["reason"], nine["comparison"]) == (
        9,
        "skipped",
        "too_few_questions",
        None,
    )
    assert (nine["mean_a"], nine["mean_b"]) == (0.0, 1.0)
    ten = en_en(run(MIN_CELL_N))
    assert (ten["n"], ten["status"], ten["reason"]) == (10, "ok", None)
    assert ten["comparison"]["verdict"] == "b_better"


def test_no_detectable_difference_cell() -> None:
    # five wins (+1) and five losses (-1): mean diff 0, the interval spans 0
    cell = en_en(run(10, diffs=[1.0] * 5 + [-1.0] * 5))
    c = cell["comparison"]
    assert c["mean_diff"] == 0.0
    assert (c["wins"], c["losses"], c["ties"]) == (5, 5, 0)
    assert c["verdict"] == "no_detectable_difference"


def test_mcnemar_n_can_be_below_cell_n() -> None:
    cell = en_en(run(10, hit_n=8))  # only 8 questions have a Hit@B value in both runs
    assert cell["n"] == 10
    mc = cell["comparison"]["mcnemar"]
    # 8 pairs, all b_only: p = min(1, 2 * P(Bin(8, 1/2) <= 0)) = 2 / 256
    assert (mc["n"], mc["a_only"], mc["b_only"]) == (8, 0, 8)
    assert mc["p_value"] == 2 / 256


def test_strata_mismatch_counts_paired_questions_with_different_labels() -> None:
    ids = [f"q{i:02d}" for i in range(10)]
    a = rows(10)
    b = rows(10)
    b[0] = replace(b[0], evidence_language="bn")
    s = build_compare_splits(a, b, ids, dict.fromkeys(ids, 0.0), dict.fromkeys(ids, 1.0), {})
    assert s is not None and s["strata_mismatch"] == 1
    # a paired question missing from run B's rows also counts
    s = build_compare_splits(a, b[:8], ids, dict.fromkeys(ids, 0.0), dict.fromkeys(ids, 1.0), {})
    assert s is not None and s["strata_mismatch"] == 3
    assert s["inference"] == "exploratory"


def test_null_when_either_run_has_no_strata() -> None:
    ids = [f"q{i:02d}" for i in range(10)]
    bare = [
        StrataRow(
            question_id=q,
            status="done",
            trace_id=uuid4(),
            question_language=None,
            question_register=None,
            evidence_language=None,
        )
        for q in ids
    ]
    z = dict.fromkeys(ids, 0.0)
    assert build_compare_splits(rows(10), bare, ids, z, z, {}) is None
    assert build_compare_splits(bare, rows(10), ids, z, z, {}) is None


def test_lower_is_better_metric_negates_cell_values_and_drops_mcnemar() -> None:
    # B's value is 1.0 higher on all 10 questions; for a lower-is-better answer metric that is
    # a loss for B, so the cell verdict is a_better. Means stay raw; McNemar is null.
    ids = [f"q{i:02d}" for i in range(10)]
    va, vb = dict.fromkeys(ids, 0.0), dict.fromkeys(ids, 1.0)
    splits = build_compare_splits(
        rows(10), rows(10), ids, va, vb, {}, higher=False, mcnemar_metric=None
    )
    c = en_en(splits)
    assert (c["mean_a"], c["mean_b"]) == (0.0, 1.0)
    assert c["comparison"]["verdict"] == "a_better"
    assert c["comparison"]["mean_diff"] == -1.0
    assert (c["comparison"]["wins"], c["comparison"]["losses"]) == (0, 10)
    assert c["comparison"]["mcnemar"] is None
    # the API schema must accept the null McNemar (was a 500 on GET /comparisons)
    out = CompareSplitsOut.model_validate(splits)
    cell = out.by_language_pair[0].comparison
    assert cell is not None
    assert cell.mcnemar is None
    # same data, higher-is-better: B wins
    assert en_en(run(10))["comparison"]["verdict"] == "b_better"
