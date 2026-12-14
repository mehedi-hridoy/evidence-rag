"""Curate the agent-drafted candidates into the frozen golden set (ADR-0023, #18).

    python3 golden/fastapi/drafting/curate.py sheet    # candidates.jsonl -> review.md
    (edit review.md: set each `decision:`, rewrite questions, write unanswerables)
    cd backend && uv run python ../golden/fastapi/drafting/curate.py freeze   # -> ../v1.jsonl

`sheet` refuses to overwrite a review.md you have started editing; pass --force to do so.
`freeze` validates every record with the project loader, so it runs under `uv run`.
`edited` is computed, not typed: true when the question or answer differs from the draft.
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANDIDATES = HERE / "candidates.jsonl"
SHEET = HERE / "review.md"
FROZEN = HERE.parent / "v1.jsonl"
UNANSWERABLE_SLOTS = 12
MIN_UNANSWERABLE = 9
TARGET_TOTAL = 60
DRAFT_ONLY_KEYS = ("source_file", "section", "issue", "needs_user_rewrite")


def _load_candidates() -> list[dict[str, object]]:
    lines = CANDIDATES.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _one_line(text: object) -> str:
    return " ".join(str(text).split())


def sheet(force: bool) -> None:
    if SHEET.exists() and not force:
        if re.search(r"^decision: (keep|drop)\s*$", SHEET.read_text(encoding="utf-8"), re.M):
            sys.exit(f"{SHEET} already has decisions in it; pass --force to regenerate it")
    rows = _load_candidates()
    by_section = Counter(str(r["section"]) for r in rows)
    out = [
        "# Golden set A: curation sheet",
        "",
        "For each candidate, set `decision:` to `keep` or `drop`. To fix a question or answer,",
        "edit its `Q:` or `A:` line in place (one line each). Changed text marks the record",
        "`edited: true` automatically. Leave the `>` evidence lines alone.",
        "",
        f"Target ({TARGET_TOTAL} in total): about 51 answerable plus at least "
        f"{MIN_UNANSWERABLE} unanswerable that you write yourself (the last part). Keep the",
        "section and type mix roughly proportional. Candidates per section: "
        + ", ".join(f"{s} {n}" for s, n in by_section.most_common())
        + ".",
        "",
        "Part 1 lists the paraphrased candidates **without their evidence**: rewrite each `Q:`",
        "in your own words before you look at the source (ADR-0023 rule 2). Their evidence is",
        "in part 3, for checking the answer afterwards. Freeze refuses a kept paraphrased",
        "question that is still identical to the draft.",
        "",
    ]
    para = [r for r in rows if r["paraphrased"]]
    plain = [r for r in rows if not r["paraphrased"]]
    out += ["# Part 1: rewrite blind", ""]
    for r in para:
        out += [
            f"## {r['id']} · {r['section']} · {r['type']} · paraphrased",
            f"Q: {_one_line(r['question'])}",
            f"A: {_one_line(r['reference_answer'])}",
            "decision: ",
            "",
        ]
    out += ["# Part 2: review", ""]
    for r in plain:
        out += [
            f"## {r['id']} · {r['section']} · {r['type']}",
            f"Q: {_one_line(r['question'])}",
            f"A: {_one_line(r['reference_answer'])}",
        ]
        for ev in r["evidence"]:  # type: ignore[attr-defined]
            out.append(f"> ({ev['doc']}) {_one_line(ev['text'])}")
        out += ["decision: ", ""]
    out += ["# Part 3: evidence for the paraphrased candidates (open after rewriting)", ""]
    for r in para:
        out.append(f"### {r['id']}")
        for ev in r["evidence"]:  # type: ignore[attr-defined]
            out.append(f"> ({ev['doc']}) {_one_line(ev['text'])}")
        out.append("")
    out += [
        "# Part 4: unanswerable questions (yours)",
        "",
        "Plausible questions a FastAPI user might ask whose answer is NOT in corpus A",
        "(e.g. about another framework, a feature FastAPI lacks, or a version-specific fact",
        "the docs do not state). Leave unused slots empty.",
        "",
    ]
    for i in range(1, UNANSWERABLE_SLOTS + 1):
        out += [f"## ua-{i:03d} · unanswerable", "Q: ", ""]
    SHEET.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {SHEET} ({len(para)} blind rewrites, {len(plain)} to review)")


def _parse_sheet() -> dict[str, dict[str, str]]:
    blocks: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for line in SHEET.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            qid = line[3:].split("·")[0].strip()
            current = blocks.setdefault(qid, {})
        elif line.startswith("#"):
            current = None
        elif current is not None:
            for key, prefix in (("Q", "Q:"), ("A", "A:"), ("decision", "decision:")):
                if line.startswith(prefix):
                    current[key] = line[len(prefix) :].strip()
    return blocks


def freeze() -> None:
    from evidencerag.adapters.golden import load_golden  # needs `uv run` from backend/

    blocks = _parse_sheet()
    errors: list[str] = []
    records: list[dict[str, object]] = []
    for cand in _load_candidates():
        qid = str(cand["id"])
        b = blocks.get(qid, {})
        decision = b.get("decision", "")
        if decision == "drop":
            continue
        if decision != "keep":
            errors.append(f"{qid}: decision is {decision!r}, expected keep or drop")
            continue
        q, a = b.get("Q", ""), b.get("A", "")
        edited = q != _one_line(cand["question"]) or a != _one_line(cand["reference_answer"])
        if cand["paraphrased"] and q == _one_line(cand["question"]):
            errors.append(f"{qid}: paraphrased question kept without a blind rewrite")
        rec = {k: v for k, v in cand.items() if k not in DRAFT_ONLY_KEYS}
        rec.update(question=q, reference_answer=a, edited=edited)
        records.append(rec)
    unanswerable = [
        {
            "id": qid,
            "question": b["Q"],
            "type": "unanswerable",
            "paraphrased": False,
            "answerable": False,
            "reference_answer": "",
            "evidence": [],
            "drafted_by": "user",
            "edited": False,
        }
        for qid, b in blocks.items()
        if qid.startswith("ua-") and b.get("Q")
    ]
    if len(unanswerable) < MIN_UNANSWERABLE:
        errors.append(f"{len(unanswerable)} unanswerable questions, need at least {MIN_UNANSWERABLE}")
    if errors:
        sys.exit("not frozen:\n  " + "\n  ".join(errors))
    records += unanswerable
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    tmp = FROZEN.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    golden = load_golden(tmp)  # raises on any invalid record
    tmp.replace(FROZEN)
    types = Counter(q.type.value for q in golden.questions)
    print(f"froze {len(golden.questions)} questions to {FROZEN} (sha256 {golden.sha256[:12]})")
    print(f"  types: {dict(types)}; edited: {sum(q.edited for q in golden.questions)}")
    if len(golden.questions) != TARGET_TOTAL:
        print(f"  note: target is {TARGET_TOTAL}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "sheet":
        sheet(force="--force" in sys.argv)
    elif cmd == "freeze":
        freeze()
    else:
        sys.exit(__doc__)
