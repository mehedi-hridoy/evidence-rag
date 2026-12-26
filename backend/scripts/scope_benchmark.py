"""Does the evidence reach the model when a topic is one mention, or a whole section? (ADR-0070)

Three question sets per corpus, no language model:
  needle  a word that occurs in one place only: is that passage in the context?
  scope   the title of a section of 4 or more passages: what share of the section is?
  golden  the reviewed dev questions: is their evidence there? (nothing may get worse)

    EVIDENCERAG_DATABASE_URL=... uv run python scripts/scope_benchmark.py NAME=BUILD_ID=GOLDEN ...
"""

import json
import os
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
from sentence_transformers import SentenceTransformer

from evidencerag.adapters.golden import load_golden
from evidencerag.core.evaluation.split import Split, assign_splits
from evidencerag.core.lexical.bm25 import Bm25Index
from evidencerag.core.lexical.tokenize import tokenize
from evidencerag.core.retrieval.scope import Passage, choose

SEED, N_NEEDLE, N_SCOPE = 7, 120, 60


def boot(values: list[float]) -> str:
    a, rng = np.array(values), np.random.default_rng(SEED)
    means = a[rng.integers(0, len(a), (2000, len(a)))].mean(axis=1)
    return f"{a.mean():.3f} [{np.quantile(means, 0.025):.3f}, {np.quantile(means, 0.975):.3f}]"


def cut(ids: list[Any], tokens: dict[Any, int], budget: int) -> list[Any]:
    out, total = [], 0
    for c in ids:
        if total + tokens[c] > budget:
            break
        out.append(c)
        total += tokens[c]
    return out


def main() -> None:
    db = psycopg.connect(os.environ["EVIDENCERAG_DATABASE_URL"])
    db.read_only = True
    for arg in sys.argv[1:]:
        name, build, golden = arg.split("=")
        rows = db.execute(
            "SELECT c.id, c.document_id, d.filename, c.start_char, c.end_char, c.token_count,"
            " c.heading_path, substr(d.text, c.start_char + 1, c.end_char - c.start_char),"
            " e.vector::text, b.embed_model, b.embed_revision FROM chunks c"
            " JOIN documents d ON d.id = c.document_id JOIN index_builds b ON b.id = c.build_id"
            " JOIN embeddings e ON e.text_hash = c.text_hash AND e.model = b.embed_model"
            " AND e.revision = b.embed_revision WHERE c.build_id = %s"
            " ORDER BY c.document_id, c.ord",
            (build,),
        ).fetchall()
        vectors = np.array([json.loads(r[8]) for r in rows], dtype=np.float32)
        model = SentenceTransformer(rows[0][9], revision=rows[0][10], device="cpu")
        texts = [r[7] for r in rows]
        passages = [Passage(id=r[0], document=r[1], tokens=r[5], path=tuple(r[6])) for r in rows]
        index = Bm25Index.build(
            list(zip([r[0] for r in rows], texts, strict=True)), stopwords="none"
        )
        at = {r[0]: i for i, r in enumerate(rows)}
        tokens = {p.id: p.tokens for p in passages}
        rng = random.Random(SEED)

        places: dict[str, set[int]] = defaultdict(set)
        for i, t in enumerate(texts):
            for w in set(tokenize(t, stopwords="none")):
                places[w].add(i)
        rare = sorted(
            w
            for w, p in places.items()
            if (len(p) == 1 or (len(p) == 2 and max(p) - min(p) == 1))
            and re.fullmatch(r"[a-z]{6,14}|[\u0980-\u09ff]{5,14}", w)
        )
        sections: dict[tuple[object, ...], list[int]] = defaultdict(list)
        for i, r in enumerate(rows):
            if r[6]:
                sections[(r[1], *r[6])].append(i)
        big = sorted(((k, v) for k, v in sections.items() if len(v) >= 4), key=lambda kv: kv[1][0])
        questions: list[tuple[str, str, list[set[int]]]] = []
        for w in rng.sample(rare, min(N_NEEDLE, len(rare))):
            ask = (
                f"{w} সম্পর্কে কী বলা আছে?"
                if "\u0980" <= w[0] <= "\u09ff"
                else f"What does it say about {w}?"
            )
            questions.append(("needle", ask, [places[w]]))
        titles = Counter(str(k[-1]).strip().lower() for k in sections)
        # "Translations" in a changelog names 80 sections: nobody could answer that question.
        big = [(k, v) for k, v in big if titles[str(k[-1]).strip().lower()] == 1]
        for key, members in rng.sample(big, min(N_SCOPE, len(big))):
            doc = Path(rows[members[0]][2]).stem.replace("-", " ")
            title = re.sub(r"\{.*?\}|[`*#]", "", str(key[-1])).strip()
            bn = re.search("[\u0980-\u09ff]", title)
            about = title if len(key) <= 2 else f"{title} ({doc})"
            questions.append(
                (
                    "scope",
                    f"{about} সম্পর্কে বলো" if bn else f"Tell me about {about}",
                    [{m} for m in members],
                )
            )
        lines = Path(golden).read_text().splitlines()
        assigned = assign_splits(load_golden(Path(golden)).questions)  # tuning never sees test
        dev = {str(q) for q, part in assigned.items() if part is Split.DEV}
        for line in lines:
            q = json.loads(line)
            if not q["answerable"] or q["id"] not in dev:
                continue
            need = []
            for ev in q["evidence"]:
                hit = {
                    i
                    for i, r in enumerate(rows)
                    if r[2].endswith(ev["doc"].rsplit("/", 1)[-1])
                    and ev["text"].strip()[:80] in r[7]
                }
                if hit:
                    need.append(hit)
            if need:
                questions.append(("golden", q["question"], need))

        qv = model.encode([f"query: {q}" for _, q, _ in questions], normalize_embeddings=True)
        ranks = np.argsort(-(qv @ vectors.T), axis=1)[:, :50]
        blind = [Passage(id=p.id, document=p.document, tokens=p.tokens, path=()) for p in passages]
        result: dict[tuple[str, str], list[float]] = defaultdict(list)
        spent: dict[tuple[str, str], list[float]] = defaultdict(list)
        for (kind, q, need), order in zip(questions, ranks, strict=True):
            dense = [rows[i][0] for i in order]
            bm = [h.chunk_id for h in index.search(q, k=50)]
            score: dict[object, float] = defaultdict(float)
            for ranking in (dense, bm):
                for r, c in enumerate(ranking, start=1):
                    score[c] += 1 / (60 + r)
            hybrid = sorted(score, key=lambda c: -score[c])

            words = index.rare_words(q)
            systems = {
                "dense 2000 (live today)": cut(dense, tokens, 2000),
                "dense 5000": cut(dense, tokens, 5000),
                "hybrid RRF 5000": cut(hybrid, tokens, 5000),
                "ours 5000": [c.id for c in choose(q, passages, dense, words, budget=5000)],
                "ours 5000, no headings": [
                    c.id for c in choose(q, blind, dense, words, budget=5000)
                ],
            }
            for label, ids in systems.items():
                got = {at[c] for c in ids}
                result[kind, label].append(sum(bool(n & got) for n in need) / len(need))
                spent[kind, label].append(sum(passages[i].tokens for i in got))
        print(f"\n### {name}: {len(rows)} passages")
        for kind in ("needle", "scope", "golden"):
            print(
                f"| {kind}, n = {sum(k == kind for k, _, _ in questions)} | in context | tokens |\n"
                "|---|---|---|"
            )
            for (k, label), values in result.items():
                if k == kind:
                    print(f"| {label} | {boot(values)} | {np.mean(spent[k, label]):.0f} |")


if __name__ == "__main__":
    main()
