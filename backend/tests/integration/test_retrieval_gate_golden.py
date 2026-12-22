"""#170: BM25-only CI gate on golden/fastapi/v1.jsonl (dev split) over a committed corpus subset.

Tolerance 0. Refresh: ``UPDATE_RETRIEVAL_BASELINE=1`` (see ``retrieval_gate`` docstring).
"""

import os
from dataclasses import replace
from typing import Any

import pytest
from retrieval_gate import (
    GOLDEN_BASELINE_PATH,
    GOLDEN_CONFIGS,
    compare,
    golden_subject,
    improvements,
    load_baseline,
    measure_all,
    verify_subset,
    write_baseline,
)
from run_fixtures import run_async

from evidencerag.adapters.storage.db import Pool
from evidencerag.services import retrieval

pytestmark = pytest.mark.integration


def _measure(url: str, configs: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    async def scenario(pool: Pool) -> dict[str, dict[str, float]]:
        return await measure_all(pool, await golden_subject(pool), configs or GOLDEN_CONFIGS)

    return run_async(url, scenario)


def test_subset_matches_manifest() -> None:
    assert verify_subset() == []


def test_golden_metrics_match_baseline(migrated_db_url: str) -> None:
    measured = _measure(migrated_db_url)
    if os.environ.get("UPDATE_RETRIEVAL_BASELINE") == "1":
        write_baseline(measured, GOLDEN_BASELINE_PATH)
        pytest.skip("golden baseline rewritten; review and commit retrieval_gate_golden.json")
    baseline = load_baseline(GOLDEN_BASELINE_PATH)
    diff = compare(baseline, measured)
    assert not diff, "retrieval regression:\n" + "\n".join(diff)
    gains = improvements(baseline, measured)
    assert not gains, "metrics improved; adopt deliberately:\n" + "\n".join(gains)


@pytest.mark.parametrize("change", [{"retrieval_k": 1}, {"bm25_b": 0.0}, {"bm25_k1": 0.01}])
def test_golden_gate_fails_on_seeded_regression(
    migrated_db_url: str, change: dict[str, Any]
) -> None:
    degraded = {"bm25": {**GOLDEN_CONFIGS["bm25"], **change}}
    diff = compare(load_baseline(GOLDEN_BASELINE_PATH), _measure(migrated_db_url, degraded))
    assert any(line.startswith("bm25.") for line in diff), diff


def test_golden_gate_fails_on_reversed_ranking(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = retrieval.retrieve

    def flip(stage: Any) -> Any:
        if stage is None:
            return None
        hits = tuple(replace(h, rank=n) for n, h in enumerate(reversed(stage.hits), start=1))
        return replace(stage, hits=hits)

    async def reversed_retrieve(*args: Any, **kwargs: Any) -> retrieval.Retrieved:
        out = await real(*args, **kwargs)
        hits = [replace(h, rank=n) for n, h in enumerate(reversed(out.hits), start=1)]
        return retrieval.Retrieved(
            hits=hits, vector=flip(out.vector), bm25=flip(out.bm25), fused=flip(out.fused)
        )

    from evidencerag.services import runs

    monkeypatch.setattr(runs, "retrieve", reversed_retrieve)
    diff = compare(load_baseline(GOLDEN_BASELINE_PATH), _measure(migrated_db_url))
    assert any("mrr_at_k" in line for line in diff), diff
