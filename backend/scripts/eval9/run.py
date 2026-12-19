"""EVAL-9 (#145): agreement and accuracy of the ``mnli`` and ``llm`` multilingual verifiers on
hand-labelled claims.

    python scripts/eval9/run.py --csv scripts/eval9/claims.csv --out results.jsonl \\
        [--verifiers mnli,llm] [--model erag-qwen3.5-4b-q4km] [--base-url http://127.0.0.1:11434]
    python scripts/eval9/run.py --csv ... --out results.jsonl --report-only

CSV columns: ``id, kind, claim, context, gold, labeler`` (``gold`` is ``supported`` or
``unsupported``). Each row is one claim cited to one context chunk and goes through the project
verifier exactly as ``verify_answer`` would call it. A row counts as predicted ``supported`` only
for the verdict ``supported``; ``uncited`` and ``misattributed`` cannot occur with one cited chunk,
so everything else is ``unsupported``. A verifier error (parse_error) counts as a miss and is
reported. Results append to ``--out`` (one JSON line per row x verifier; finished pairs are
skipped, so a rerun resumes). Prints n, accuracy with a Wilson 95% interval, mnli-vs-llm
agreement and Cohen's kappa, and per-kind accuracy. Foreground and single-threaded: run it on
a quiet machine.
"""

import argparse
import asyncio
import csv
import json
import math
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, Verifier

NIL = ChunkId(uuid.UUID(int=1))


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def kappa(a: list[bool], b: list[bool]) -> float:
    n = len(a)
    if n == 0:
        return float("nan")
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return float("nan") if pe == 1 else (po - pe) / (1 - pe)


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r["gold"] not in {"supported", "unsupported"}:
            raise SystemExit(f"{r['id']}: gold must be supported|unsupported, got {r['gold']!r}")
    return rows


def make_verifier(name: str, args: argparse.Namespace) -> Verifier:
    from evidencerag.adapters.verifiers.factory import make_multilingual_verifier
    from evidencerag.domain.pipeline import MultilingualVerifyConfig

    if name == "mnli":
        return make_multilingual_verifier(
            MultilingualVerifyConfig(kind="mnli"),
            llm=None,
            default_model="",  # type: ignore[arg-type]
        )
    import httpx

    from evidencerag.adapters.llm.openai_compat import OpenAICompatClient

    client = OpenAICompatClient(
        f"{args.base_url}/v1",
        "ollama",
        timeout=httpx.Timeout(connect=10.0, read=args.timeout, write=30.0, pool=10.0),
        first_token_timeout_s=args.timeout,
        reasoning_effort="none",
    )
    return make_multilingual_verifier(
        MultilingualVerifyConfig(kind="llm", model=args.model), llm=client, default_model=args.model
    )


async def predict(verifier: Verifier, row: dict[str, str]) -> dict[str, Any]:
    claim = Claim(sentence_idx=0, text=row["claim"], cited=(NIL,), marker_count=1)
    started = time.perf_counter()
    try:
        out = await verifier.verify([claim], {NIL: row["context"]})
    except Exception as exc:  # a run must survive one bad call
        return {"pred": None, "error": type(exc).__name__, "ms": _ms(started)}
    if out.error is not None or out.verdicts is None:
        return {"pred": None, "error": out.error, "ms": _ms(started)}
    v = out.verdicts[0]
    return {"pred": v.verdict == "supported", "verdict": v.verdict, "score": v.score,
            "error": None, "ms": _ms(started)}  # fmt: skip


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, 1)


def report(rows: list[dict[str, str]], results: dict[tuple[str, str], dict[str, Any]]) -> None:
    names = sorted({v for _, v in results})
    gold = {r["id"]: r["gold"] == "supported" for r in rows}
    print(f"\nrows in csv: {len(rows)}  labeler: {sorted({r['labeler'] for r in rows})}")
    ok: dict[str, dict[str, bool]] = {}
    for v in names:
        done = {i: results[(i, v)] for i in gold if (i, v) in results}
        n = len(done)
        hits = {i: r["pred"] is not None and r["pred"] == gold[i] for i, r in done.items()}
        ok[v] = hits
        k = sum(hits.values())
        lo, hi = wilson(k, n)
        errs = sum(r["pred"] is None for r in done.values())
        ms = sorted(r["ms"] for r in done.values())
        med = ms[len(ms) // 2] if ms else float("nan")
        print(f"{v}: n={n} accuracy={k / n:.3f} (Wilson95 {lo:.3f}-{hi:.3f}) errors={errs} "
              f"median_ms={med:.0f}")  # fmt: skip
        tp = sum(r["pred"] is True and gold[i] for i, r in done.items())
        fp = sum(r["pred"] is True and not gold[i] for i, r in done.items())
        fn = sum(r["pred"] is not True and gold[i] for i, r in done.items())
        tn = n - tp - fp - fn
        print(f"   supported-vs-not: TP={tp} FP={fp} FN={fn} TN={tn}")
        by_kind: Counter[str] = Counter()
        tot: Counter[str] = Counter()
        for r in rows:
            if r["id"] in hits:
                tot[r["kind"]] += 1
                by_kind[r["kind"]] += hits[r["id"]]
        print("   by kind: " + ", ".join(f"{k_} {by_kind[k_]}/{tot[k_]}" for k_ in sorted(tot)))
    if len(names) == 2:
        both = [i for i in gold if all((i, v) in results for v in names)]
        a = [results[(i, names[0])]["pred"] is True for i in both]
        b = [results[(i, names[1])]["pred"] is True for i in both]
        agree = sum(x == y for x, y in zip(a, b, strict=True))
        print(f"agreement {names[0]} vs {names[1]}: {agree}/{len(both)} = "
              f"{agree / len(both):.3f}, kappa={kappa(a, b):.3f}")  # fmt: skip


async def main_async(args: argparse.Namespace) -> None:
    rows = load_rows(args.csv)
    if args.limit:
        rows = rows[: args.limit]
    results: dict[tuple[str, str], dict[str, Any]] = {}
    if args.out.exists():
        for line in args.out.read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            results[(d["id"], d["verifier"])] = d
    if not args.report_only:
        for name in args.verifiers.split(","):
            verifier = make_verifier(name, args)
            with args.out.open("a", encoding="utf-8") as f:
                for row in rows:
                    if (row["id"], name) in results:
                        continue
                    res = {"id": row["id"], "verifier": name, **await predict(verifier, row)}
                    results[(row["id"], name)] = res
                    f.write(json.dumps(res, ensure_ascii=False) + "\n")
                    f.flush()
                    print(f"{name} {row['id']} gold={row['gold']} -> {res.get('verdict')} "
                          f"{res['ms']:.0f}ms", flush=True)  # fmt: skip
    report(rows, results)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--csv", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--verifiers", default="mnli,llm")
    ap.add_argument("--model", default="erag-qwen3.5-4b-q4km")
    ap.add_argument("--base-url", default="http://127.0.0.1:11434")
    ap.add_argument("--timeout", type=float, default=240.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--report-only", action="store_true")
    asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    main()
