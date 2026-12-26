"""Counting graded answers for the results dashboard (ADR-0057). Pure."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GradedAnswer:
    answerable: bool | None
    abstained: bool | None  # None: not computed yet
    grades: Mapping[str, float | None]  # judge model -> correctness (0, 0.5 or 1)


@dataclass(frozen=True, slots=True, kw_only=True)
class AnswerCounts:
    """Questions with an answer in the documents: right + partly + wrong + refused + ungraded =
    answerable. Questions without one: correctly_refused of unanswerable."""

    judge_model: str
    answerable: int
    right: int
    partly: int
    wrong: int
    refused: int  # said "not found" although the documents have the answer
    ungraded: int  # the judge gave no usable grade
    unanswerable: int
    correctly_refused: int


def count_answers(rows: Sequence[GradedAnswer]) -> AnswerCounts | None:
    """``None`` until refusals are computed for every row and a judge has graded something.

    With several judges, the one with the most grades counts (ties: by name)."""
    rows = [r for r in rows if r.answerable is not None]
    if not rows or any(r.abstained is None for r in rows):
        return None
    per_judge = Counter(m for r in rows for m, v in r.grades.items() if v is not None)
    if not per_judge:
        return None
    judge = min(per_judge, key=lambda m: (-per_judge[m], m))
    out: Counter[str] = Counter()
    for r in rows:
        if not r.answerable:
            out["unanswerable"] += 1
            out["correctly_refused"] += bool(r.abstained)
            continue
        out["answerable"] += 1
        grade = r.grades.get(judge)
        if r.abstained:
            out["refused"] += 1
        elif grade is None:
            out["ungraded"] += 1
        else:
            out["right" if grade >= 1 else "partly" if grade > 0 else "wrong"] += 1
    return AnswerCounts(
        judge_model=judge,
        answerable=out["answerable"],
        right=out["right"],
        partly=out["partly"],
        wrong=out["wrong"],
        refused=out["refused"],
        ungraded=out["ungraded"],
        unanswerable=out["unanswerable"],
        correctly_refused=out["correctly_refused"],
    )
