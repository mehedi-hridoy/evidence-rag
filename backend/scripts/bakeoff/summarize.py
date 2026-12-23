"""Summarise bake-off results into ``<out>/summary.md`` and a hand-grading sheet.

    python scripts/bakeoff/summarize.py [--out scripts/bakeoff/results]

Reads every ``<model>.jsonl``. Manual correctness comes from ``<out>/grades.csv``
(``model,id,correct`` with 1 or 0); the sheet ``grading-sheet.csv`` lists what to grade, with
the question, expected answer and model answer. Copy graded rows to ``grades.csv``.
"""

import argparse
import csv
import json
import math
import statistics
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def p90(xs: list[float]) -> float:
    s = sorted(xs)
    return s[min(len(s) - 1, math.ceil(0.9 * len(s)) - 1)]


def med_p90(rows: list[dict[str, Any]], key: str) -> str:
    xs = [float(r[key]) for r in rows if r.get(key) is not None]
    return f"{statistics.median(xs):.1f} / {p90(xs):.1f}" if xs else "n/a"


def rate(num: int, den: int) -> str:
    return f"{num / den:.0%} ({num}/{den})" if den else "n/a"


def load_grades(path: Path) -> dict[tuple[str, str], int]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as f:
        return {
            (r["model"], r["id"]): int(r["correct"])
            for r in csv.DictReader(f)
            if r["correct"] != ""
        }


def is_error(r: dict[str, Any]) -> bool:
    """Errored rows are excluded from every metric. Older native rows lack an ``error`` field:
    a native row with no finish reason never saw Ollama's final message (truncated stream)."""
    if r.get("error"):
        return True
    return r.get("path") == "native" and r.get("finish_reason") is None


def metrics(rows: list[dict[str, Any]], grades: dict[tuple[str, str], int]) -> dict[str, str]:
    abst = [r for r in rows if r["abstained"]]
    unans = [r for r in rows if not r["answerable"]]
    answered = [r for r in rows if r["answerable"] and not r["abstained"]]
    graded = [grades[(r["model"], r["id"])] for r in rows if (r["model"], r["id"]) in grades]
    return {
        "items": str(len(rows)),
        "prompt tok/s (median / p90)": med_p90(rows, "prompt_tok_s"),
        "decode tok/s (median / p90)": med_p90(rows, "decode_tok_s"),
        "first token s (median / p90)": med_p90(rows, "first_token_s"),
        "total s (median / p90)": med_p90(rows, "total_s"),
        "abstention precision": rate(sum(not r["answerable"] for r in abst), len(abst)),
        "abstention recall": rate(sum(r["abstained"] for r in unans), len(unans)),
        "citation presence (answered)": rate(sum(r["has_marker"] for r in answered), len(answered)),
        "valid markers (answered)": rate(sum(r["valid_markers"] for r in answered), len(answered)),
        "language match": rate(sum(r["language_match"] for r in rows), len(rows)),
        "correct (manual)": rate(sum(graded), len(graded)) if graded else "ungraded",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    args = ap.parse_args()
    files = sorted(p for p in args.out.glob("*.jsonl"))
    grades = load_grades(args.out / "grades.csv")
    by_model: dict[str, list[dict[str, Any]]] = {}
    for p in files:
        latest: dict[str, dict[str, Any]] = {}  # a rerun appends; the last row per id wins
        for ln in p.read_text("utf-8").splitlines():
            if ln:
                r = json.loads(ln)
                latest[r["id"]] = r
        by_model[p.stem] = list(latest.values())
    errors = {m: [r["id"] for r in rows if is_error(r)] for m, rows in by_model.items()}
    all_rows = by_model
    by_model = {m: [r for r in rows if not is_error(r)] for m, rows in all_rows.items()}
    lines = ["# Bake-off summary (#137)", ""]
    for model, rows in by_model.items():
        lines += [f"## {model}", "", "| metric | value |", "|---|---|"]
        lines.append(f"| errors (excluded) | {len(errors[model])} {errors[model] or ''} |")
        lines += [f"| {k} | {v} |" for k, v in metrics(rows, grades).items()]
        lines += [
            "",
            "By group:",
            "",
            "| group | items | abstention recall | language match | citation |",
        ]
        lines += ["|---|---|---|---|---|"]
        groups = {
            "English": lambda r: r["lang"] == "en" and not r["cross_language"],
            "Bangla": lambda r: r["lang"] == "bn" and not r["cross_language"],
            "cross-language": lambda r: r["cross_language"],
            "dialect/colloquial": lambda r: r["register"] != "standard",
        }
        for name, pred in groups.items():
            g = [r for r in rows if pred(r)]
            if not g:
                continue
            m = metrics(g, grades)
            lines.append(
                f"| {name} | {len(g)} | {m['abstention recall']} | {m['language match']} "
                f"| {m['citation presence (answered)']} |"
            )
        lines.append("")
    if len(by_model) > 1:
        keys = list(metrics(next(iter(by_model.values())), grades))
        lines += ["## Side by side", "", "| metric | " + " | ".join(by_model) + " |"]
        lines += ["|---|" + "---|" * len(by_model)]
        table = {m: metrics(rows, grades) for m, rows in by_model.items()}
        lines += [f"| {k} | " + " | ".join(table[m][k] for m in by_model) + " |" for k in keys]
        lines.append(
            "| errors (excluded) | " + " | ".join(str(len(errors[m])) for m in by_model) + " |"
        )
        lines.append("")
    (args.out / "summary.md").write_text("\n".join(lines), "utf-8")
    with (args.out / "grading-sheet.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "id", "correct", "question", "expected", "answer"])
        for model, rows in by_model.items():
            for r in rows:
                done = grades.get((model, r["id"]), "")
                w.writerow([model, r["id"], done, r["question"], r["expected"], r["text"]])
    print(f"wrote {args.out / 'summary.md'} and grading-sheet.csv for {len(by_model)} model(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
