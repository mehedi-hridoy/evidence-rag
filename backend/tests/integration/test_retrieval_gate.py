"""WB-8: CI retrieval regression gate (deterministic, no LLM calls).

Regenerate the baseline with ``UPDATE_RETRIEVAL_BASELINE=1`` (see docs/experiments/README.md).
"""

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from retrieval_gate import (
    CONFIGS,
    compare,
    fixture_subject,
    improvements,
    load_baseline,
    measure_all,
    write_baseline,
)
from run_fixtures import run_async

from evidencerag.adapters.storage.db import Pool
from evidencerag.services import retrieval

pytestmark = pytest.mark.integration


def test_retrieval_metrics_match_baseline(migrated_db_url: str, tmp_path: Path) -> None:
    async def scenario(pool: Pool) -> dict[str, dict[str, float]]:
        return await measure_all(pool, await fixture_subject(pool, tmp_path))

    measured = run_async(migrated_db_url, scenario)
    if os.environ.get("UPDATE_RETRIEVAL_BASELINE") == "1":
        write_baseline(measured)
        pytest.skip("baseline rewritten; review the diff of retrieval_gate.json and commit it")
    baseline = load_baseline()
    diff = compare(baseline, measured)
    assert not diff, "retrieval regression:\n" + "\n".join(diff)
    gains = improvements(baseline, measured)
    assert not gains, (
        "metrics improved; adopt deliberately (UPDATE_RETRIEVAL_BASELINE=1):\n" + "\n".join(gains)
    )


def test_gate_fails_on_seeded_regression_k_reduced(migrated_db_url: str, tmp_path: Path) -> None:
    degraded: dict[str, dict[str, Any]] = {n: {**c, "retrieval_k": 1} for n, c in CONFIGS.items()}

    async def scenario(pool: Pool) -> dict[str, dict[str, float]]:
        return await measure_all(pool, await fixture_subject(pool, tmp_path), degraded)

    diff = compare(load_baseline(), run_async(migrated_db_url, scenario))
    assert diff and any("recall_at_budget" in line and "baseline" in line for line in diff)


@pytest.mark.parametrize(
    "change", [{"retrieval_k": 2}, {"bm25_b": 0.0}, {"bm25_k1": 0.01, "bm25_b": 0.0}]
)
def test_gate_fails_on_subtle_regression(
    migrated_db_url: str, tmp_path: Path, change: dict[str, Any]
) -> None:
    degraded = {"bm25": {**CONFIGS["bm25"], **change}}

    async def scenario(pool: Pool) -> dict[str, dict[str, float]]:
        return await measure_all(pool, await fixture_subject(pool, tmp_path), degraded)

    diff = compare(load_baseline(), run_async(migrated_db_url, scenario))
    assert any(line.startswith("bm25.") for line in diff), diff


def test_gate_fails_on_seeded_regression_reversed_ranking(
    migrated_db_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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

    async def scenario(pool: Pool) -> dict[str, dict[str, float]]:
        return await measure_all(pool, await fixture_subject(pool, tmp_path))

    diff = compare(load_baseline(), run_async(migrated_db_url, scenario))
    assert any("mrr_at_k" in line for line in diff), diff


def test_compare_message_is_readable_and_tolerance_applies() -> None:
    base = {"tolerance": 0.0, "cases": {"bm25": {"mrr_at_k": 0.5}}}
    assert compare(base, {"bm25": {"mrr_at_k": 0.5}}) == []
    [line] = compare(base, {"bm25": {"mrr_at_k": 0.4}})
    assert line.startswith("bm25.mrr_at_k: baseline 0.500000 -> measured 0.4")
    assert compare({**base, "tolerance": 0.2}, {"bm25": {"mrr_at_k": 0.4}}) == []
