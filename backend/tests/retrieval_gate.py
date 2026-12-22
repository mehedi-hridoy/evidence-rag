"""WB-8 retrieval regression gate: deterministic metrics against a committed baseline.

Runs retrieval-only evaluation runs (no LLM, fake embedder, BM25) over the fixture corpus and
golden of ``run_fixtures`` and compares the mean ``recall_at_budget`` and ``mrr_at_k`` (as
``services/metrics.py`` names them) with ``tests/baselines/retrieval_gate.json``.

Switching to the frozen golden set: replace ``fixture_subject`` with a function that returns a
``Subject`` built from ``load_golden(<repo>/golden/fastapi/v1.jsonl)`` and a ready build of the
ingested corpus, then regenerate the baseline (docs/experiments/README.md).
"""

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from fakes import FakeTokenizer, content_hash, fake_parser
from run_fixtures import question, write_golden

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.evaluation.split import Split
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import ChunkerSpec
from evidencerag.services import index_build as build_svc
from evidencerag.services import metrics, run_reports, runs

CORPUS = Path(__file__).parent / "baselines" / "gate_corpus.txt"
QUESTIONS = Path(__file__).parent / "baselines" / "gate_questions.json"
BASELINE_PATH = Path(__file__).parent / "baselines" / "retrieval_gate.json"
BUDGET = 1000  # 3 of the 6 fixture chunks fit (300 tokens each)
THETA = 0.5
GATED = ("recall_at_budget", "mrr_at_k")
DECIMALS = 9  # Postgres avg() order can differ in the last bits
COMMIT = "retrieval-gate"
CONFIGS: dict[str, dict[str, Any]] = {
    "bm25": {"retriever": "bm25", "retrieval_k": 8},
    "hybrid": {"retriever": "hybrid", "retrieval_k": 8},
}


@dataclass(frozen=True)
class Subject:
    golden: GoldenSet
    build_id: UUID


def _chunker() -> ChunkerSpec:
    """TEST-ONLY: one chunk per line of the corpus, 300 tokens each (a budget of 1000 = 3)."""

    def fn(
        *,
        document_id: DocumentId,
        text: str,
        sections: Sequence[Section],
        tokens: Sequence[tuple[int, int]],
    ) -> list[Chunk]:
        out: list[Chunk] = []
        pos = 0
        for n, line in enumerate(text.split("\n")):
            out.append(
                Chunk(
                    document_id=document_id,
                    ord=n,
                    start=pos,
                    end=pos + len(line),
                    token_count=300,
                    heading_path=(),
                    text=line,
                )
            )
            pos += len(line) + 1
        return out

    return ChunkerSpec(name="lines", version="t300", params={}, fn=fn)


def fixture_golden(directory: Path) -> GoldenSet:
    rows = [
        question(
            f"fa-{i:03d}",
            q,
            "multi_passage" if len(ev) > 1 else "direct",
            [("corpus.md", e) for e in ev],
        )
        for i, (q, ev) in enumerate(json.loads(QUESTIONS.read_text("utf-8")), start=1)
    ]
    return load_golden(write_golden(directory, rows))


async def fixture_subject(pool: Pool, directory: Path) -> Subject:
    text = CORPUS.read_text("utf-8").rstrip("\n")
    async with pool.connection() as conn, conn.transaction():
        coll = await collections_repo.insert(conn, "gate")
        await documents_repo.insert_or_get(
            conn,
            collection_id=coll.id,
            filename="corpus.md",
            content_hash=content_hash(text),
            parsed=fake_parser(text.encode()),
            language="en",
        )
    out = await build_svc.build_index(
        pool,
        collection_id=coll.id,
        chunker=_chunker(),
        tokenizer=FakeTokenizer(),
        embedder=CachedEmbedder(FakeEmbedder(), PgEmbeddingCache(pool)),
        activate=True,
    )
    return Subject(fixture_golden(directory), out.build.id)


async def measure(pool: Pool, subject: Subject, config: dict[str, Any]) -> dict[str, float]:
    """Run one config over the subject and return the gated mean metrics."""
    run_id: UUID = await runs.start_run(
        pool,
        build_id=subject.build_id,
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
    return {k: round(float(got[k]), DECIMALS) for k in GATED}


async def measure_all(
    pool: Pool, subject: Subject, configs: dict[str, dict[str, Any]] | None = None
) -> dict[str, dict[str, float]]:
    return {name: await measure(pool, subject, cfg) for name, cfg in (configs or CONFIGS).items()}


def load_baseline() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    return data


def write_baseline(measured: dict[str, dict[str, float]]) -> None:
    """Rewrite the baseline values; budget, theta and the existing tolerance are kept."""
    if os.environ.get("CI"):
        raise RuntimeError("refusing to rewrite the retrieval baseline in CI")
    old = load_baseline()
    doc = {
        "budget": BUDGET,
        "theta": THETA,
        "tolerance": old["tolerance"],
        "cases": {
            k: {m: round(v, DECIMALS) for m, v in sorted(c.items())}
            for k, c in sorted(measured.items())
        },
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
            if got.get(metric) is None or round(got[metric], DECIMALS) < round(
                base - tol, DECIMALS
            ):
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
        if measured.get(case, {}).get(m) is not None
        and round(measured[case][m], DECIMALS) > round(base + tol, DECIMALS)
    ]
