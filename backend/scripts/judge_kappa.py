"""Judge validation (EVAL-8): Cohen's kappa of a judge against a labels CSV.

    uv run python scripts/judge_kappa.py labels.csv --metric correctness \\
        --judge-model erag-gemma4-e4b-q4km --labeller agent [--json]

``labels.csv`` has the columns ``trace_id,label`` (correctness: 1, 0.5, 0 or
correct/partial/incorrect; faithfulness: 1, 0 or faithful/unfaithful). ``--labeller`` is
required and printed: ``human`` or ``agent``. The judge's values come from ``metric_values``
(run ``evidencerag judge`` first). The gate is the unweighted Cohen's kappa >= 0.6, else the report
says UNTRUSTED. Correctness also shows linear and quadratic weighted kappa (not gated).
Percentile bootstrap CI, fixed seed. Exit codes: 0 trusted, 3 untrusted, 4 provisional (agent
labels never count as "trusted").
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from evidencerag.adapters.storage.db import create_pool
from evidencerag.services import judge_agreement as ja
from evidencerag.services.errors import ServiceError
from evidencerag.settings import Settings


async def main(args: argparse.Namespace) -> int:
    labels = ja.parse_labels_csv(Path(args.labels).read_text(encoding="utf-8"), args.metric)
    pool = create_pool(Settings().database_url)
    await pool.open()
    try:
        report = await ja.judge_agreement(
            pool,
            labels=labels,
            metric=args.metric,
            judge_model=args.judge_model,
            labeller=args.labeller,
            resamples=args.resamples,
            seed=args.seed,
        )
    finally:
        await pool.close()
    if args.json:
        print(json.dumps(ja.report_json(report), indent=2, sort_keys=True, default=str))
    else:
        print(ja.format_report(report))
    return ja.exit_code(report)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("labels", help="CSV with trace_id,label")
    ap.add_argument("--metric", choices=("correctness", "faithfulness"), required=True)
    ap.add_argument("--judge-model", required=True)
    ap.add_argument("--labeller", choices=("human", "agent"), required=True)
    ap.add_argument("--resamples", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--json", action="store_true")
    try:
        sys.exit(asyncio.run(main(ap.parse_args())))
    except ServiceError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        sys.exit(1)
