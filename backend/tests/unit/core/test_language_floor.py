"""The language floor (ADR-0048). Names give the language: e = en, b = bn, o = other, u = None."""

import random
from uuid import UUID

import pytest

from evidencerag.core.retrieval.language_floor import language_floor
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.retrieval import Hit, LabelledHit

LANGUAGES = {"e": "en", "b": "bn", "o": "other", "u": None}
KIND_ID = {"e": 1, "b": 2, "o": 3, "u": 4}


def ranking(spec: str) -> list[LabelledHit]:
    """``"e1 b1"``: hits in score order; input ranks are deliberately junk."""
    return [
        LabelledHit(
            hit=Hit(
                chunk_id=ChunkId(UUID(int=KIND_ID[name[0]] * 1000 + int(name[1:]))),
                rank=99,
                score=1.0 - i / 1000,
            ),
            language=LANGUAGES[name[0]],
        )
        for i, name in enumerate(spec.split())
    ]


def names(hits: list[LabelledHit]) -> str:
    prefix = {v: k for k, v in KIND_ID.items()}
    return " ".join(
        f"{prefix[h.hit.chunk_id.int // 1000]}{h.hit.chunk_id.int % 1000}" for h in hits
    )


@pytest.mark.parametrize(
    ("spec", "want"),
    [
        # positions 4 and 8 find no bn in the three before them
        ("e1 e2 e3 e4 e5 e6 e7 e8 b1 b2", "e1 e2 e3 b1 e4 e5 e6 b2"),
        # b1 already covers position 4; positions 5-7 are en, so position 8 takes b2
        ("e1 b1 e2 e3 e4 e5 e6 e7 b2", "e1 b1 e2 e3 e4 e5 e6 b2"),
        ("e1 e2 e3 e4 e5 e6 e7 e8", "e1 e2 e3 e4 e5 e6 e7 e8"),
    ],
)
def test_worked_examples(spec: str, want: str) -> None:
    assert names(language_floor(ranking(spec), every=4, limit=8)) == want


def test_every_two_alternates_while_both_languages_last() -> None:
    # p2: bn missing -> b1; p4: bn missing from [e2] -> b2; then only e3 is left
    got = language_floor(ranking("e1 e2 e3 b1 b2"), every=2, limit=5)
    assert names(got) == "e1 b1 e2 b2 e3"


def test_the_english_floor_works_the_same_way() -> None:
    got = language_floor(ranking("b1 b2 b3 b4 e1"), every=4, limit=4)
    assert names(got) == "b1 b2 b3 e1"


def test_ranks_are_renumbered_and_scores_and_labels_kept() -> None:
    hits = ranking("e1 e2 e3 e4 b1")
    out = language_floor(hits, every=4, limit=5)
    assert [h.hit.rank for h in out] == [1, 2, 3, 4, 5]
    promoted = out[3]
    assert promoted.language == "bn" and promoted.hit.score == hits[4].hit.score
    assert promoted.hit.score < out[4].hit.score  # scores are not monotonic


def test_limit_below_every_keeps_score_order() -> None:
    assert names(language_floor(ranking("e1 e2 e3 e4 b1"), every=4, limit=3)) == "e1 e2 e3"


def test_empty_input() -> None:
    assert language_floor([], every=4, limit=20) == []


@pytest.mark.parametrize(("every", "limit"), [(1, 5), (0, 5), (-4, 5), (4, 0), (4, -1)])
def test_invalid_arguments(every: int, limit: int) -> None:
    with pytest.raises(ValueError, match="must be >="):
        language_floor(ranking("e1"), every=every, limit=limit)


@pytest.mark.parametrize("kind", ["e", "b", "o", "u"])
def test_one_language_is_the_input_order(kind: str) -> None:
    spec = " ".join(f"{kind}{i}" for i in range(1, 13))
    hits = ranking(spec)
    out = language_floor(hits, every=4, limit=10)
    assert [(h.hit.chunk_id, h.hit.score, h.language) for h in out] == [
        (h.hit.chunk_id, h.hit.score, h.language) for h in hits[:10]
    ]


def test_missing_language_that_runs_out_is_filled_by_score() -> None:
    # b1 is used at position 4; position 8 wants bn, none is left
    got = language_floor(ranking("e1 e2 e3 e4 e5 e6 e7 e8 b1"), every=4, limit=9)
    assert names(got) == "e1 e2 e3 b1 e4 e5 e6 e7 e8"


def test_other_and_unlabelled_are_never_promoted() -> None:
    # position 4 wants bn: o and u ranked higher than b1 are skipped over
    got = language_floor(ranking("e1 e2 e3 o1 u1 b1"), every=4, limit=6)
    assert names(got) == "e1 e2 e3 b1 o1 u1"
    # with no bn at all nothing is promoted
    got = language_floor(ranking("e1 e2 e3 e4 o1 u1"), every=4, limit=6)
    assert names(got) == "e1 e2 e3 e4 o1 u1"


def test_other_and_unlabelled_do_not_satisfy_the_floor() -> None:
    # before position 4 there is no en and no bn: the best of either is promoted
    got = language_floor(ranking("o1 u1 o2 o3 e1 b1"), every=4, limit=6)
    assert names(got) == "o1 u1 o2 e1 o3 b1"


@pytest.mark.parametrize("seed", range(200))
def test_random_rankings(seed: int) -> None:
    rng = random.Random(seed)
    counts = dict.fromkeys("ebou", 0)
    spec = []
    for _ in range(rng.randint(0, 30)):
        kind = rng.choices("ebou", weights=[6, 3, 1, 1])[0]
        counts[kind] += 1
        spec.append(f"{kind}{counts[kind]}")
    every, limit = rng.randint(2, 6), rng.randint(1, 30)
    hits = ranking(" ".join(spec))
    out = names(language_floor(hits, every=every, limit=limit)).split()

    assert len(out) == min(limit, len(hits)) and len(set(out)) == len(out)
    for kind in "ebou":  # order within a language never changes, and no chunk is skipped
        got = [x for x in out if x[0] == kind]
        assert got == [x for x in spec if x[0] == kind][: len(got)]
    first_seven = names(language_floor(hits, every=4, limit=limit)).split()[:7]
    if len(first_seven) == 7:
        assert len(set(first_seven) & set(spec[:7])) >= 6
