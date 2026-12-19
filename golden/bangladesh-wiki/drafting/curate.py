"""Curate the agent-drafted candidates into the frozen golden set B v1 (ING-7, issue #163).

    cd backend && uv run python ../golden/bangladesh-wiki/drafting/curate.py freeze

Unlike set A there is no human review sheet: the user delegated curation to the agents on
2026-12-19, so this script is the curation step. It is strict and deterministic:

1. every evidence quote must occur verbatim (NFC) in its corpus document;
2. every unanswerable record carries `absent_terms` (English and Bangla); each term must
   occur in NO corpus document, so absence is checked, not assumed;
3. ids in DROP are removed (each with its reason below);
4. the distribution floors (language, register, cross-language, unanswerable) must hold;
5. drafting-only keys are stripped, the result is validated with the project loader and
   written to ../v1.jsonl (refuses to overwrite unless --force).

Needs `uv run` (it imports the project loader) and the corpus on disk (`scripts/corpus_b.py fetch`).
"""

import json
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CORPUS = ROOT / "corpus" / "bangladesh-wiki"
CANDIDATES = HERE / "candidates.jsonl"
FROZEN = HERE.parent / "v1.jsonl"
DRAFT_ONLY_KEYS = ("source_file", "cross_language", "needs_native_review", "absent_terms", "note")
MIN_TOTAL = 30
MIN_CROSS = 6
MIN_NON_STANDARD = 6
MIN_UNANSWERABLE = 8

# Candidate id -> reason for leaving it out of v1. Filled during curation.
DROP: dict[str, str] = {
    "gb-037": "answer covers the port but the evidence sentence covers only the area",
}


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _read(doc: str) -> str:
    return _nfc((CORPUS / doc).read_text(encoding="utf-8"))


def _load() -> list[dict[str, object]]:
    lines = CANDIDATES.read_text(encoding="utf-8").split("\n")
    return [json.loads(line) for line in lines if line.strip()]


def freeze(force: bool) -> None:
    from evidencerag.adapters.golden import GoldenFormatError, load_golden  # needs `uv run`

    if FROZEN.exists() and not force:
        sys.exit(f"{FROZEN} exists and runs may pin its sha256; bump the version or pass --force")
    docs = {
        p.relative_to(CORPUS).as_posix(): _nfc(p.read_text("utf-8")) for p in CORPUS.rglob("*.md")
    }
    errors: list[str] = []
    records: list[dict[str, object]] = []
    for cand in _load():
        qid = str(cand["id"])
        if qid in DROP:
            continue
        for ev in cand["evidence"]:  # type: ignore[attr-defined]
            text = docs.get(ev["doc"])
            if text is None:
                errors.append(f"{qid}: unknown doc {ev['doc']}")
            elif _nfc(ev["text"]) not in text:
                errors.append(f"{qid}: quote not verbatim in {ev['doc']}: {ev['text'][:50]!r}")
        if cand["type"] == "unanswerable":
            terms = cand.get("absent_terms") or []
            langs = {"bn" if any("ঀ" <= c <= "৿" for c in t) else "en" for t in terms}
            if langs != {"en", "bn"}:
                errors.append(f"{qid}: absent_terms must hold English and Bangla terms")
            for term in terms:
                hits = [d for d, t in docs.items() if _nfc(term).casefold() in t.casefold()]
                if hits:
                    errors.append(f"{qid}: absent term {term!r} occurs in {hits[:3]}")
        records.append({k: v for k, v in cand.items() if k not in DRAFT_ONLY_KEYS})
        records[-1].update(drafted_by="agent", edited=False)
    kept = {str(r["id"]): r for r in records}
    cands = {str(c["id"]): c for c in _load() if str(c["id"]) in kept}
    cross = sum(bool(c["cross_language"]) for c in cands.values())
    non_std = sum(c.get("register") != "standard" for c in cands.values())
    unans = sum(c["type"] == "unanswerable" for c in cands.values())
    for name, got, floor in (
        ("total", len(records), MIN_TOTAL),
        ("cross-language", cross, MIN_CROSS),
        ("non-standard register", non_std, MIN_NON_STANDARD),
        ("unanswerable", unans, MIN_UNANSWERABLE),
    ):
        if got < floor:
            errors.append(f"{name}: {got} < {floor}")
    if errors:
        sys.exit("not frozen:\n  " + "\n  ".join(errors))
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    tmp = FROZEN.with_suffix(".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        try:
            golden = load_golden(tmp)
        except GoldenFormatError as exc:
            sys.exit(f"not frozen: {exc}")
        tmp.replace(FROZEN)
    finally:
        tmp.unlink(missing_ok=True)
    qs = golden.questions
    print(f"froze {len(qs)} questions to {FROZEN} (sha256 {golden.sha256[:12]})")
    print(f"  language: {dict(Counter(q.language for q in qs))}")
    print(f"  register: {dict(Counter(q.register for q in qs))}")
    print(f"  type: {dict(Counter(q.type.value for q in qs))}")
    print(
        f"  cross-language: {cross}; native review needed: "
        f"{sum(bool(c['needs_native_review']) for c in cands.values())}"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "freeze":
        freeze(force="--force" in sys.argv)
    else:
        sys.exit(__doc__)
