"""stratify / has_strata (#152). Hand-worked values in the comments."""

from evidencerag.core.evaluation.strata import StratumItem, has_strata, stratify

R: tuple[str, str] = ("recall", "h1")
H: tuple[str, str] = ("hit", "h2")


def item(
    q: str | None,
    d: str | None,
    v: float | None = None,
    *,
    reg: str | None = None,
    done: bool = True,
) -> StratumItem:
    return StratumItem(
        query_language=q,
        register=reg,
        evidence_language=d,
        values={R: v, H: 1.0} if done else {},
    )


def pair(i: StratumItem) -> tuple[str, ...] | None:
    if i.query_language is None or i.evidence_language is None:
        return None
    return (i.query_language, i.evidence_language)


GRID = [("en", "en"), ("en", "bn"), ("bn", "en"), ("bn", "bn")]


def test_full_grid_with_empty_cells_in_fixed_order() -> None:
    items = [item("bn", "bn", 1.0), item("bn", "bn", 0.0), item("en", "en", 0.5)]
    cells = stratify(items, pair, GRID, [R])
    assert [c.key for c in cells] == GRID
    # bn-bn: (1.0 + 0.0) / 2 = 0.5 over n 2; en-en: 0.5 over n 1; the rest are empty
    assert [(c.n_questions, c.stats[R]) for c in cells] == [
        (1, (0.5, 1)),
        (0, (None, 0)),
        (0, (None, 0)),
        (2, (0.5, 2)),
    ]


def test_none_value_counts_in_n_questions_not_n() -> None:
    items = [item("en", "en", 1.0), item("en", "en", None), item("en", "en", 0.0)]
    (cell, *_) = stratify(items, pair, GRID, [R])
    # mean over the two values: (1.0 + 0.0) / 2; three questions
    assert (cell.n_questions, cell.stats[R]) == (3, (0.5, 2))


def test_not_done_item_counts_as_question_without_values() -> None:
    items = [item("en", "en", 1.0), item("en", "en", done=False)]
    (cell, *_) = stratify(items, pair, GRID, [R, H])
    assert cell.n_questions == 2
    assert cell.stats == {R: (1.0, 1), H: (1.0, 1)}


def test_untagged_item_is_left_out() -> None:
    items = [item("en", None, 1.0), item(None, "en", 1.0), item("en", "en", 0.0)]
    cells = stratify(items, pair, GRID, [R])
    assert sum(c.n_questions for c in cells) == 1


def test_other_is_appended_after_grid_sorted() -> None:
    items = [item("bn", "other", 1.0), item("en", "other", 0.0), item("en", "en", 1.0)]
    cells = stratify(items, pair, GRID, [R])
    assert [c.key for c in cells] == [*GRID, ("bn", "other"), ("en", "other")]
    assert cells[-1].stats[R] == (0.0, 1)


def test_single_key_strata() -> None:
    items = [item("en", "en", 1.0, reg="dialect"), item("bn", "bn", 0.0, reg="dialect")]
    cells = stratify(
        items,
        lambda i: None if i.register is None else (i.register,),
        [("standard",), ("dialect",)],
        [R],
    )
    assert [(c.key, c.n_questions, c.stats[R]) for c in cells] == [
        (("standard",), 0, (None, 0)),
        (("dialect",), 2, (0.5, 2)),
    ]


def test_has_strata() -> None:
    assert not has_strata([])
    assert not has_strata([item(None, None, 1.0), item(None, "en", 1.0)])
    assert has_strata([item(None, None), item("en", None)])
    assert has_strata([item(None, None, reg="dialect")])
