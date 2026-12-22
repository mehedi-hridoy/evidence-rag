"""Curate the agent-drafted candidates into the frozen golden set B v1 (ING-7, issue #163).

    cd backend && uv run python ../golden/bangladesh-wiki/drafting/curate.py freeze

Unlike set A there is no human review sheet: the user delegated curation to the agents on
2026-12-19, so this script is the curation step. It is strict and deterministic:

1. every evidence quote must occur verbatim (NFC) in its corpus document;
2. every unanswerable record carries `absent_terms` (English and Bangla); each term must
   occur in NO corpus document, so absence is checked, not assumed;
3. ids in DROP are removed (each with its reason below);
4. every cross-language item whose evidence is ONLY in the other language carries
   `absent_in_question_lang`: terms that must NOT occur in the question-language article of
   the same topic, so the fact cannot be answered from the question's own language. These
   terms are lexical (the value, plus attribute terms where a distinctive one exists). They
   cannot see the same attribute stated with another value, so that was checked by reading the
   question-language article for every cross-language item (see the README);
5. every near-miss unanswerable names a `topic`: the English and Bangla article of that topic
   exist and contain the `topic_terms`, while the asked-for fact is absent corpus-wide;
6. the distribution floors (language, register, cross-language per direction, paraphrase,
   unanswerable and near-miss) must hold;
7. drafting-only keys are stripped, the result is validated with the project loader and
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
DRAFT_ONLY_KEYS = (
    "source_file",
    "cross_language",
    "needs_native_review",
    "absent_terms",
    "absent_in_question_lang",
    "absent_attr_terms",
    "topic",
    "topic_terms",
    "note",
)
MIN_TOTAL = 30
MIN_CROSS_PER_DIRECTION = 6  # en question over bn-only fact, and bn question over en-only fact
MIN_NON_STANDARD = 6
MIN_UNANSWERABLE = 8
MIN_NEAR_MISS = 6
MIN_PARAPHRASED_SHARE = 0.20  # EVAL-2
MIN_PARAPHRASED = 12
MIN_PARAPHRASED_SAME_LANGUAGE = 8

# Candidate id -> reason for leaving it out of v1. Filled during curation.
DROP: dict[str, str] = {
    "gb-058": "en article gives the same attribute, other value (150 km): #173",
    "gb-059": "en article gives a song count (about 800 authentic): #173",
    "gb-063": "en article gives 113 international awards: #173",
    "gb-064": "bn article gives the same attribute, other value (86%): #173",
    "gb-015": "en article names Rajshahi as the border district: conflict",
    "gb-037": "answer covers the port but the evidence sentence covers only the area",
    "gb-018": "bn article also has the fact, so the en-only gold span was wrong (review #173)",
    "gb-019": "bn article also has the fact, so the en-only gold span was wrong (review #173)",
    "gb-020": "bn article also has the fact, so the en-only gold span was wrong (review #173)",
    "gb-036": "bn article also has the fact (it is gb-054's evidence); replaced by gb-064",
    "gb-041": "bn article partly has the fact; replaced by the dialect item gb-071",
    "gb-043": "world trivia, a score threshold catches it; replaced by near misses gb-091 to gb-097",
    "gb-045": "world trivia, a score threshold catches it; replaced by near misses gb-091 to gb-097",
    "gb-048": "world trivia, a score threshold catches it; replaced by near misses gb-091 to gb-097",
    "gb-049": "world trivia, a score threshold catches it; replaced by near misses gb-091 to gb-097",
    "gb-050": "world trivia, a score threshold catches it; replaced by near misses gb-091 to gb-097",
}


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _read(doc: str) -> str:
    return _nfc((CORPUS / doc).read_text(encoding="utf-8"))


def _load() -> list[dict[str, object]]:
    lines = CANDIDATES.read_text(encoding="utf-8").split("\n")
    return [json.loads(line) for line in lines if line.strip()]


def _hits(term: str, text: str) -> bool:
    return _nfc(term).casefold() in text.casefold()


def _check_absence(qid: str, cand: dict[str, object], docs: dict[str, str]) -> list[str]:
    """Cross-language items: the fact is absent from the question-language article.
    Near-miss unanswerables: the topic is in the corpus (both languages)."""
    errors: list[str] = []
    lang = str(cand["language"])
    evidence = cand["evidence"]  # type: ignore[assignment]
    other = [e["doc"] for e in evidence if not e["doc"].startswith(lang + "/")]  # type: ignore[index]
    if evidence and len(other) == len(evidence):  # evidence only in the other language
        terms = cand.get("absent_in_question_lang") or []
        if not terms:
            errors.append(f"{qid}: cross-language item needs absent_in_question_lang terms")
        for doc in sorted(set(other)):
            twin = f"{lang}/{doc.split('/', 1)[1]}"
            if twin not in docs:
                errors.append(f"{qid}: no {twin} to check absence against")
                continue
            # Value terms plus (where a lexical one exists) attribute terms: the question's
            # topic or attribute must not appear in the question-language article either.
            attrs = cand.get("absent_attr_terms") or []
            for term in [*terms, *attrs]:  # type: ignore[attr-defined]
                if _hits(term, docs[twin]):
                    errors.append(f"{qid}: term {term!r} occurs in {twin}: answerable in-language")
    topic = cand.get("topic")
    if topic:
        for term in cand.get("topic_terms") or []:  # type: ignore[attr-defined]
            lang_of = "bn" if any("ঀ" <= c <= "৿" for c in term) else "en"
            doc = docs.get(f"{lang_of}/{topic}.md", "")
            if not _hits(term, doc):
                errors.append(f"{qid}: topic term {term!r} not in {lang_of}/{topic}.md")
    return errors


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
        errors += _check_absence(qid, cand, docs)
        records.append({k: v for k, v in cand.items() if k not in DRAFT_ONLY_KEYS})
        records[-1].update(drafted_by="agent", edited=False)
    kept = {str(r["id"]): r for r in records}
    cands = {str(c["id"]): c for c in _load() if str(c["id"]) in kept}
    cross = sum(bool(c["cross_language"]) for c in cands.values())
    direction = Counter(
        c["language"]
        for c in cands.values()
        if c["evidence"]
        and all(not e["doc"].startswith(str(c["language"]) + "/") for e in c["evidence"])  # type: ignore[attr-defined,index]
    )
    para = [c for c in cands.values() if c["paraphrased"]]
    para_same = sum(
        all(e["doc"].startswith(str(c["language"]) + "/") for e in c["evidence"])  # type: ignore[attr-defined,index]
        for c in para
    )
    near_miss = sum(bool(c.get("topic")) for c in cands.values())
    non_std = sum(c.get("register") != "standard" for c in cands.values())
    unans = sum(c["type"] == "unanswerable" for c in cands.values())
    for name, got, floor in (
        ("total", len(records), MIN_TOTAL),
        ("cross-language en question over bn-only fact", direction["en"], MIN_CROSS_PER_DIRECTION),
        ("cross-language bn question over en-only fact", direction["bn"], MIN_CROSS_PER_DIRECTION),
        ("paraphrased", len(para), max(MIN_PARAPHRASED, -(-len(records) * 20 // 100))),
        ("paraphrased, same language", para_same, MIN_PARAPHRASED_SAME_LANGUAGE),
        ("near-miss unanswerable", near_miss, MIN_NEAR_MISS),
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
    print(f"  paraphrased: {len(para)} ({para_same} same-language); near-miss: {near_miss}")
    print(f"  cross-language only-in-other-language: {dict(direction)}")
    print(
        f"  cross-language: {cross}; native review needed: "
        f"{sum(bool(c['needs_native_review']) for c in cands.values())}"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "freeze":
        freeze(force="--force" in sys.argv)
    else:
        sys.exit(__doc__)
