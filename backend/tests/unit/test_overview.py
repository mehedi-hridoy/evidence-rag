"""Counting graded answers for the results dashboard (ADR-0057)."""

from evidencerag.core.evaluation.overview import GradedAnswer, count_answers


def row(answerable: bool | None, abstained: bool | None, **grades: float | None) -> GradedAnswer:
    return GradedAnswer(answerable, abstained, grades)


def test_every_answerable_question_lands_in_exactly_one_group() -> None:
    c = count_answers(
        [
            row(True, False, j=1.0),
            row(True, False, j=0.5),
            row(True, False, j=0.0),
            row(True, True, j=1.0),  # a refusal is a refusal, whatever the judge said
            row(True, False, j=None),
            row(True, False),
            row(False, True, j=1.0),
            row(False, False, j=0.0),
        ]
    )
    assert c is not None
    assert (c.right, c.partly, c.wrong, c.refused, c.ungraded) == (1, 1, 1, 1, 2)
    assert c.right + c.partly + c.wrong + c.refused + c.ungraded == c.answerable == 6
    assert (c.unanswerable, c.correctly_refused) == (2, 1)


def test_the_judge_with_the_most_grades_counts() -> None:
    c = count_answers([row(True, False, a=0.0, b=1.0), row(True, False, b=1.0)])
    assert c is not None
    assert (c.judge_model, c.right) == ("b", 2)


def test_nothing_is_reported_before_the_data_is_complete() -> None:
    assert count_answers([]) is None
    assert count_answers([row(True, None, j=1.0)]) is None  # refusals not computed
    assert count_answers([row(True, False)]) is None  # nobody graded
    assert count_answers([row(None, False, j=1.0)]) is None  # not known if answerable
