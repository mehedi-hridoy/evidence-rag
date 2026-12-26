"""Curate the agent-drafted candidates into the frozen golden set (ADR-0023, #18).

    python3 golden/fastapi/drafting/curate.py sheet    # candidates.jsonl -> review.md
    (edit review.md: set each `decision:`, rewrite questions, write unanswerables)
    cd backend && uv run python ../golden/fastapi/drafting/curate.py freeze   # -> ../v1.jsonl

`sheet` refuses to overwrite a review.md you have edited; `freeze` refuses to overwrite an
existing v1.jsonl. Pass --force to either. The sheet parser is strict: a repeated id, a
second Q:/A:/decision: line, an unknown id or a wrapped line stops the freeze.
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
    text = "\n".join(out)
    if SHEET.exists() and not force and SHEET.read_text(encoding="utf-8") != text:
        sys.exit(f"{SHEET} has edits (it differs from a fresh sheet); pass --force to discard them")
    SHEET.write_text(text, encoding="utf-8")
    print(f"wrote {SHEET} ({len(para)} blind rewrites, {len(plain)} to review)")


_UA_ID = re.compile(r"ua-\d{3}")
_KEYS = (("Q", "Q:"), ("A", "A:"), ("decision", "decision:"))


def _parse_sheet(candidate_ids: set[str]) -> dict[str, dict[str, str]]:
    """Strict: any line it cannot place is an error, so no edit is ever silently dropped."""
    blocks: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    errors: list[str] = []
    for n, line in enumerate(SHEET.read_text(encoding="utf-8").splitlines(), start=1):
        if line.startswith("## "):
            qid = line[3:].split("·")[0].strip()
            if qid in blocks:
                errors.append(f"line {n}: {qid} appears twice (renumber the copy)")
            elif qid not in candidate_ids and not _UA_ID.fullmatch(qid):
                errors.append(f"line {n}: unknown id {qid!r} (candidates or ua-NNN only)")
            current = blocks.setdefault(qid, {})
            current["_line"] = str(n)
        elif line.startswith("#"):
            current = None
        elif current is not None and line.strip() and not line.startswith(">"):
            for key, prefix in _KEYS:
                if line.startswith(prefix):
                    if key in current:
                        errors.append(f"line {n}: second {prefix} in this block")
                    current[key] = line[len(prefix) :].strip()
                    break
            else:
                errors.append(
                    f"line {n}: unexpected text in a block (keep Q:/A: on one line): {line[:60]!r}"
                )
    if errors:
        sys.exit("review.md has problems, nothing frozen:\n  " + "\n  ".join(errors))
    return blocks


def freeze(force: bool) -> None:
    from evidencerag.adapters.golden import GoldenFormatError, load_golden  # `uv run`, backend/

    if FROZEN.exists() and not force:
        sys.exit(f"{FROZEN} exists and runs may pin its sha256; bump the version or pass --force")
    candidates = _load_candidates()
    blocks = _parse_sheet({str(c["id"]) for c in candidates})
    errors: list[str] = []
    records: list[dict[str, object]] = []
    for cand in candidates:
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
            "drafted_by": "agent",  # agent-authored under the 2026-12-19 delegation
            "edited": False,
        }
        for qid, b in blocks.items()
        if qid.startswith("ua-") and b.get("Q")
    ]
    if len(unanswerable) < MIN_UNANSWERABLE:
        errors.append(f"{len(unanswerable)} unanswerable, need at least {MIN_UNANSWERABLE}")
    if errors:
        sys.exit("not frozen:\n  " + "\n  ".join(errors))
    records += unanswerable
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    tmp = FROZEN.with_suffix(".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        try:
            golden = load_golden(tmp)
        except GoldenFormatError as exc:
            m = re.match(r"line (\d+):", str(exc))  # the line of the tmp file = kept record n
            qid = records[int(m.group(1)) - 1]["id"] if m else "?"
            sys.exit(f"not frozen: question {qid}: {exc}")
        tmp.replace(FROZEN)
    finally:
        tmp.unlink(missing_ok=True)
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
        freeze(force="--force" in sys.argv)
    else:
        sys.exit(__doc__)
