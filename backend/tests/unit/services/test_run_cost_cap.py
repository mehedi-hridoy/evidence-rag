"""The answer-run cost estimate: 1 call per answer, +1 when a verifier kind is llm."""

from typing import Any

import pytest

from evidencerag.domain.pipeline import ChatConfig
from evidencerag.services.errors import CostCapExceeded
from evidencerag.services.runs import _check_cost_cap

BASE: dict[str, Any] = {"model": "m", "retrieval_k": 4, "budget_tokens": 100}


def chat(verify: dict[str, Any] | None) -> ChatConfig:
    return ChatConfig.from_body({**BASE, **({"verify": verify} if verify else {})}, "h")


@pytest.mark.parametrize(
    ("verify", "per_item"),
    [
        (None, 1),
        ({"kind": "fake"}, 1),
        ({"kind": "llm", "model": "m"}, 2),
        ({"kind": "nli", "multilingual": {"kind": "llm", "model": "m"}}, 2),
        ({"kind": "nli", "multilingual": {"kind": "fake"}}, 1),
    ],
)
def test_estimate_is_pending_times_calls_per_item(
    verify: dict[str, Any] | None, per_item: int
) -> None:
    cfg = chat(verify)
    _check_cost_cap(cfg, 10, 10 * per_item, "run")  # exactly at the cap: allowed
    with pytest.raises(CostCapExceeded, match=f"up to {10 * per_item} "):
        _check_cost_cap(cfg, 10, 10 * per_item - 1, "run")
