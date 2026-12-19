"""WB-8 retrieval regression gate: deterministic metrics against a committed baseline.

Runs retrieval-only evaluation runs (no LLM, fake embedder, BM25) over the fixture corpus and
golden of ``run_fixtures`` and compares the mean ``recall_at_budget`` and ``mrr_at_k`` (as
``services/metrics.py`` names them) with ``tests/baselines/retrieval_gate.json``.

Switching to the frozen golden set: replace ``fixture_subject`` with a function that returns a
``Subject`` built from ``load_golden(<repo>/golden/fastapi/v1.jsonl)`` and a ready build of the
ingested corpus, then regenerate the baseline (docs/experiments/README.md).
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from run_fixtures import World, make_world, question, write_golden

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation.split import Split
from evidencerag.services import metrics, run_reports, runs

BASELINE_PATH = Path(__file__).parent / "baselines" / "retrieval_gate.json"
BUDGET = 1000  # 3 of the 6 fixture chunks fit (300 tokens each)
THETA = 0.5
GATED = ("recall_at_budget", "mrr_at_k")
COMMIT = "retrieval-gate"
CONFIGS: dict[str, dict[str, Any]] = {
    "bm25": {"retriever": "bm25", "retrieval_k": 6},
    "hybrid": {"retriever": "hybrid", "retrieval_k": 6},
}


@dataclass(frozen=True)
class Subject:
    golden: GoldenSet
    world: World


def fixture_golden(directory: Path) -> GoldenSet:
    gold = {
        "alpha": ("a.md", "alpha_0001"),
        "beta": ("a.md", "beta__0002"),
        "gamma": ("a.md", "gamma_0003"),
        "delta": ("a.md", "delta_0004"),
        "zulu": ("b.md", "zulu__0001"),
        "yank": ("b.md", "yank__0002"),
    }
    rows = []
    for i, (word, ev) in enumerate(gold.items()):
        rows.append(question(f"fa-{2 * i + 1:03d}", f"{word} work", evidence=[ev]))
        rows.append(
            question(f"fa-{2 * i + 2:03d}", f"how does {word} 000{i % 4 + 1}?", evidence=[ev])
        )
    pairs = [("alpha", "beta"), ("gamma", "delta"), ("zulu", "yank"), ("beta", "gamma")]
    for j, (w1, w2) in enumerate(pairs):
        rows.append(
            question(
                f"fa-{13 + j:03d}",
                f"{w1} and {w2}",
                "multi_passage",
                [gold[w1], gold[w2]],
            )
        )
    return load_golden(write_golden(directory, rows))


async def fixture_subject(pool: Pool, directory: Path) -> Subject:
    return Subject(
        fixture_golden(directory),
        await make_world(pool, tokens_per_chunk=300, embedder=FakeEmbedder()),
    )


async def measure(pool: Pool, subject: Subject, config: dict[str, Any]) -> dict[str, float]:
    """Run one config over the subject and return the gated mean metrics."""
    run_id: UUID = await runs.start_run(
        pool,
        build_id=subject.world.build_id,
        config_body=config,
        golden=subject.golden,
        split=Split.DEV,
        git_commit=COMMIT,
    )
    out = await runs.execute_run(
        pool,
        run_id=run_id,
        config_body=config,
        golden=subject.golden,
        embedder=FakeEmbedder(),
        git_commit=COMMIT,
    )
    assert out.status == "completed", out
    await metrics.compute_run_metrics(pool, run_id=run_id, golden=subject.golden)
    detail = await run_reports.get_run_detail(pool, run_id, budget=BUDGET, theta=THETA)
    got = {m["name"]: m["mean"] for m in detail["metrics"] if m["name"] in GATED}
    assert set(got) == set(GATED) and None not in got.values(), got
    return {k: float(got[k]) for k in GATED}


async def measure_all(
    pool: Pool, subject: Subject, configs: dict[str, dict[str, Any]] | None = None
) -> dict[str, dict[str, float]]:
    return {name: await measure(pool, subject, cfg) for name, cfg in (configs or CONFIGS).items()}


def load_baseline() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    return data


def write_baseline(measured: dict[str, dict[str, float]], tolerance: float = 0.0) -> None:
    doc = {
        "budget": BUDGET,
        "theta": THETA,
        "tolerance": tolerance,
        "cases": {k: {m: v for m, v in sorted(c.items())} for k, c in sorted(measured.items())},
    }
    BASELINE_PATH.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def compare(baseline: dict[str, Any], measured: dict[str, dict[str, float]]) -> list[str]:
    """Readable diff lines for every metric that fell below baseline by more than tolerance.

    Only drops fail: an improvement is reported by ``improvements`` and must be adopted
    deliberately by regenerating the baseline.
    """
    tol = float(baseline["tolerance"])
    lines: list[str] = []
    for case, want in sorted(baseline["cases"].items()):
        got = measured.get(case)
        if got is None:
            lines.append(f"{case}: missing from measurement")
            continue
        for metric, base in sorted(want.items()):
            if got.get(metric) is None or got[metric] < base - tol:
                lines.append(
                    f"{case}.{metric}: baseline {base:.6f} -> measured {got.get(metric)} "
                    f"(tolerance {tol})"
                )
    return lines


def improvements(baseline: dict[str, Any], measured: dict[str, dict[str, float]]) -> list[str]:
    tol = float(baseline["tolerance"])
    return [
        f"{case}.{m}: {base:.6f} -> {measured[case][m]:.6f}"
        for case, want in sorted(baseline["cases"].items())
        for m, base in sorted(want.items())
        if case in measured and measured[case][m] > base + tol
    ]
