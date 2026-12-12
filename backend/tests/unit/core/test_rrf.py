"""RRF by hand (ADR-0035). score(d) = sum 1/(k + rank).

k = 60. List V = [a, b, c], list B = [b, d, a].
* a: 1/61 + 1/63; b: 1/62 + 1/61; c: 1/63; d: 1/62.
* b = 0.016129 + 0.016393 = 0.032522 > a = 0.016393 + 0.015873 = 0.032266
  > d = 0.016129 > c = 0.015873.
"""

from uuid import UUID

import pytest

from evidencerag.core.retrieval.rrf import rrf
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.retrieval import Hit


def cid(n: int) -> ChunkId:
    return ChunkId(UUID(int=n))


def lst(*ns: int) -> list[Hit]:
    return [Hit(chunk_id=cid(n), rank=i + 1, score=100.0 - i) for i, n in enumerate(ns)]


A, B, C, D = 1, 2, 3, 4


def test_hand_example() -> None:
    out = rrf([lst(A, B, C), lst(B, D, A)], k=60, limit=10)
    assert [h.chunk_id for h in out] == [cid(B), cid(A), cid(D), cid(C)]
    assert [h.rank for h in out] == [1, 2, 3, 4]
    want = [1 / 62 + 1 / 61, 1 / 61 + 1 / 63, 1 / 62, 1 / 63]
    for h, s in zip(out, want, strict=True):
        assert abs(h.score - s) < 1e-15


def test_ties_break_by_first_appearance_in_list_order() -> None:
    # a is rank 1 in V only, d is rank 1 in B only: equal scores, a appears first
    out = rrf([lst(A), lst(D)], k=60, limit=10)
    assert [h.chunk_id for h in out] == [cid(A), cid(D)]
    assert out[0].score == out[1].score
    # swapping the lists swaps the tie order
    assert [h.chunk_id for h in rrf([lst(D), lst(A)], k=60, limit=10)] == [cid(D), cid(A)]


def test_k_changes_the_balance() -> None:
    # V = [x, y], B = [y, z, x]. k=1: x = 1/2+1/4 = .75, y = 1/3+1/2 = .8333 -> y first.
    # k=1000: x = 1/1001 + 1/1003, y = 1/1002 + 1/1001 -> x < y still; check z (1/1002) vs x
    out1 = rrf([lst(1, 2), lst(2, 3, 1)], k=1, limit=10)
    assert [h.chunk_id for h in out1] == [cid(2), cid(1), cid(3)]
    # k=1: z = 1/3 = .333 < x .75
    assert abs(out1[1].score - 0.75) < 1e-15


def test_limit_and_single_list_identity_and_renumbered_ranks() -> None:
    src = [Hit(chunk_id=cid(n), rank=r, score=1.0) for n, r in ((7, 5), (8, 6), (9, 7))]
    out = rrf([src], k=60, limit=2)
    assert [(h.chunk_id, h.rank) for h in out] == [(cid(7), 1), (cid(8), 2)]  # position, not rank
    assert [h.chunk_id for h in rrf([lst(3, 1, 2)], limit=10)] == [cid(3), cid(1), cid(2)]


def test_empty_inputs() -> None:
    assert rrf([], limit=5) == []
    assert rrf([[], []], limit=5) == []


@pytest.mark.parametrize("kwargs", [{"k": 0, "limit": 1}, {"k": 60, "limit": 0}])
def test_invalid(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        rrf([lst(1)], **kwargs)
