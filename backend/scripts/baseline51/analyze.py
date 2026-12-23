"""Read stored runs and print everything the retrieval reports (#51, #206) quote, as JSON.

    cd backend && uv run python scripts/baseline51/analyze.py \
        --run NAME=<RUN_ID> [--run ...] --identical A=B [...] --compare BASE=CANDIDATE [...]

``--identical`` compares two runs question by question: ``det_hash`` and the stored stages with
the timing keys removed. ``--compare`` calls ``services.compare.compare_runs`` for Recall@B (the
primary metric at B=2000, theta=0.5), Hit@B and MRR@10 at every stored budget and theta.
``--check-queries`` re-embeds the dev questions with the model and compares them with the cached
query vectors that runs read.
``--bias GOLDEN`` is the ADR-0023 rule 8 check (as reduced by ADR-0043): question-evidence
content-token recall and every run's Hit@2000 (theta=0.5), split by the golden ``--bias-by``
flag (``edited`` or ``paraphrased``). A golden set with question languages is also split by
language and by whether all evidence is in that language. Tokens come from the BM25 tokenizer
with its ``english`` stop list; recall is the share of the question's distinct tokens that
occur in its evidence quotes.
``--ranks GOLDEN`` lists, per run and answerable dev question, Recall@2000 (theta=0.5), the rank
and token position at which each gold span is covered and the documents ranked; per build, the
chunk sizes by document language. For reranked runs it also counts the (question, chunk) pairs
longer than the cross-encoder's input limit and, per gold span, the share of the span that the
cross-encoder could read.
Each run's language and register splits and each comparison's per-cell results (ADR-0044,
exploratory) are included when the run has them.
"""

import argparse
import asyncio
import json
import statistics
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np

from evidencerag.adapters.embedders.cache import text_hash
from evidencerag.adapters.embedders.factory import make_embedder_pair
from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.storage import build_content, runs_read
from evidencerag.adapters.storage import traces as traces_repo
from evidencerag.adapters.storage.db import Pool, create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.core.evaluation.split import Split
from evidencerag.core.lexical.tokenize import TOKENIZER_VERSION, tokenize
from evidencerag.domain.pipeline import RERANKER_MODEL
from evidencerag.domain.trace import deterministic_view
from evidencerag.model_pins import RERANKER_REVISION
from evidencerag.services.compare import compare_runs
from evidencerag.services.errors import ServiceError
from evidencerag.services.metrics import BUDGETS, THETAS, resolve_gold
from evidencerag.services.run_reports import get_run_detail, metric_ref
from evidencerag.settings import Settings

METRICS = ("recall_at_budget", "hit_at_budget", "mrr_at_k")


async def stored(pool: Pool, run_id: UUID) -> dict[str, tuple[str, Any, dict[str, Any]]]:
    out = {}
    async with pool.connection() as conn:
        for question_id, trace_id in await traces_repo.done_items(conn, run_id):
            trace = await traces_repo.get_trace(conn, trace_id)
            assert trace is not None
            stages = trace.stages_to_json()
            out[question_id] = (trace.det_hash(), deterministic_view(stages), stages)
    return out


def timings(items: dict[str, tuple[str, Any, dict[str, Any]]]) -> dict[str, dict[str, float]]:
    by_stage: dict[str, list[float]] = {}
    for _, _, stages in items.values():
        for name, stage in stages.items():
            if isinstance(stage, dict) and "ms" in stage:
                by_stage.setdefault(name, []).append(stage["ms"])
    return {
        name: {"n": len(v), "median_ms": statistics.median(v), "max_ms": max(v)}
        for name, v in by_stage.items()
    }


async def check_queries(pool: Pool, golden_path: Path) -> dict[str, Any]:
    embedder = make_embedder_pair(Settings().embedder)[0]
    questions = load_golden(golden_path).split(Split.DEV)
    texts = [q.text for q in questions]
    hashes = [text_hash(embedder.model_input("query", t)) for t in texts]
    cached = await PgEmbeddingCache(pool).get_many(embedder.model_id, embedder.revision, hashes)
    fresh = [(await embedder.embed("query", [t]))[0] for t in texts]
    equal = sum(
        h in cached and np.array_equal(cached[h], v) for h, v in zip(hashes, fresh, strict=True)
    )
    return {"questions": len(texts), "cached": len(cached), "bit_identical": equal}


async def bias(
    pool: Pool, golden_path: Path, ids: dict[str, UUID], by: str = "edited"
) -> dict[str, Any]:
    golden = load_golden(golden_path)
    questions = [q for q in golden.split(Split.DEV) if q.answerable]
    overlap = {}
    for q in questions:
        asked = set(tokenize(q.text, stopwords="english"))
        quoted = set(tokenize(" ".join(e.text for e in q.evidence), stopwords="english"))
        overlap[q.id] = len(asked & quoted) / len(asked)
    hit = metric_ref(
        "hit_at_budget",
        budget=2000,
        theta=0.5,
        dataset=golden.dataset,
        dataset_version=golden.version,
    )
    hits: dict[str, dict[str, float | None]] = {}
    async with pool.connection() as conn:
        for name, run_id in ids.items():
            items = await runs_read.done_item_values(
                conn, run_id, [hit.key], metric_version=rm.METRIC_VERSION
            )
            hits[name] = {q: i.values[hit.key] for q, i in items.items()}
    labels: dict[str, str] = {}
    for q in questions:
        label = f"{by}={str(getattr(q, by)).lower()}"
        if q.language is not None:
            same = all(e.doc.startswith(f"{q.language}/") for e in q.evidence)
            label = f"language={q.language},same_language_evidence={str(same).lower()},{label}"
        labels[q.id] = label
    groups = {}
    for label in sorted(set(labels.values())):
        members = [q for q, found in labels.items() if found == label]
        groups[label] = {
            "n": len(members),
            "mean_overlap": statistics.mean(overlap[q] for q in members),
            "hits_at_2000": {
                name: [sum(values[q] or 0.0 for q in members), len(members)]
                for name, values in hits.items()
            },
        }
    return {"tokenizer_version": TOKENIZER_VERSION, "stopwords": "english", "groups": groups}


def load_reranker_tokenizer() -> Any:
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(RERANKER_MODEL, revision=RERANKER_REVISION)


def visible_share(tok: Any, query: str, text: str, start: int, end: int) -> float:
    """Share of ``text[start:end]`` inside the part of ``text`` that fits the pair's input."""
    enc = tok(query, text, truncation=True, return_offsets_mapping=True)
    seen = max(
        (
            o[1]
            for o, seq in zip(enc["offset_mapping"], enc.sequence_ids(), strict=True)
            if seq == 1
        ),
        default=0,
    )
    return float(max(0, min(seen, end) - start) / (end - start))


async def ranks(pool: Pool, golden_path: Path, run_id: UUID) -> dict[str, Any]:
    """Where each answerable dev question's gold spans sit in the run's final ranking."""
    golden = load_golden(golden_path)
    questions = {q.id: q for q in golden.split(Split.DEV) if q.answerable}
    out: dict[str, Any] = {}
    pairs: dict[str, list[int]] = {}
    tok: Any = None
    async with pool.connection() as conn:
        run = await traces_repo.get_run(conn, run_id)
        assert run is not None
        documents = await build_content.build_documents(conn, run.build_id)
        by_id = {d.id: d for d in documents}
        gold = resolve_gold(questions.values(), documents)
        for question_id, trace_id in await traces_repo.done_items(conn, run_id):
            trace = await traces_repo.get_trace(conn, trace_id)
            assert trace is not None
            ranked = sorted(trace.ranked_hits() or (), key=lambda h: h.rank)
            coords = await build_content.chunk_spans(conn, [h.chunk for h in ranked])
            chunks = [
                rm.RetrievedChunk(
                    document_id=coords[h.chunk].document_id,
                    start=coords[h.chunk].start,
                    end=coords[h.chunk].end,
                    token_count=coords[h.chunk].token_count,
                )
                for h in ranked
            ]
            names = [by_id[c.document_id].filename for c in chunks]
            asked = next(q for q in golden.questions if q.id == question_id)
            if trace.rerank is not None:
                tok = tok or load_reranker_tokenizer()
                for c, name in zip(chunks, names, strict=True):
                    text = by_id[c.document_id].text[c.start : c.end]
                    key = f"question={asked.language},chunk={name.split('/')[0]}"
                    ids = tok(asked.text, text, truncation=False, verbose=False)["input_ids"]
                    pairs.setdefault(key, []).append(len(ids))
            if question_id not in questions:
                continue
            spans = []
            for span in gold[asked.id]:
                rank = next(
                    (i for i in range(1, len(chunks) + 1) if rm.coverage(span, chunks[:i]) >= 0.5),
                    None,
                )
                found: dict[str, Any] = {
                    "doc": by_id[span.document_id].filename,
                    "covered_at_rank": rank,
                    "tokens_to_rank": None
                    if rank is None
                    else sum(c.token_count for c in chunks[:rank]),
                }
                if trace.rerank is not None:
                    found["reranker_sees"] = max(
                        (
                            visible_share(
                                tok,
                                asked.text,
                                by_id[c.document_id].text[c.start : c.end],
                                max(span.start - c.start, 0),
                                min(span.end, c.end) - c.start,
                            )
                            for c in chunks
                            if c.document_id == span.document_id
                            and c.start < span.end
                            and c.end > span.start
                        ),
                        default=None,
                    )
                spans.append(found)
            out[question_id] = {
                "language": asked.language,
                "recall_at_2000": rm.recall_at_budget(gold[asked.id], chunks, 2000, 0.5),
                "chunks_in_budget": len(rm.select_within_budget(chunks, 2000)),
                "spans": spans,
                "ranked_docs": names,
            }
        cursor = await conn.execute(
            "SELECT split_part(d.filename, '/', 1), count(*), avg(c.token_count),"
            " avg(c.end_char - c.start_char) FROM chunks c JOIN documents d ON d.id = c.document_id"
            " WHERE c.build_id = %s GROUP BY 1 ORDER BY 1",
            (run.build_id,),
        )
        sizes = {
            row[0]: {"chunks": row[1], "mean_tokens": float(row[2]), "mean_chars": float(row[3])}
            for row in await cursor.fetchall()
        }
    return {
        "questions": out,
        "chunk_sizes": sizes,
        "reranker_pairs": {
            key: {
                "n": len(v),
                "median_tokens": statistics.median(v),
                "over_limit": sum(n > tok.model_max_length for n in v),
            }
            for key, v in sorted(pairs.items())
        },
    }


async def main(args: argparse.Namespace) -> None:
    ids = {name: UUID(value) for name, value in (r.split("=", 1) for r in args.run)}
    pool = create_pool(Settings().database_url)
    await pool.open(wait=True)
    try:
        result: dict[str, Any] = {"runs": {}, "identical": [], "compare": []}
        items = {name: await stored(pool, rid) for name, rid in ids.items()}
        for name, rid in ids.items():
            details = {}
            for budget in BUDGETS:
                for theta in THETAS:
                    d = await get_run_detail(pool, rid, budget=budget, theta=theta)
                    details[f"B={budget},theta={theta}"] = {
                        m["name"]: [m["mean"], m["n"]] for m in d["metrics"]
                    }
                    if (budget, theta) == (2000, 0.5):
                        head = {k: d.get(k) for k in ("config", "environment", "by_type", "splits")}
                        head["run"] = {
                            k: str(v)
                            for k, v in d.items()
                            if k in ("id", "build_id", "git_commit", "status", "split")
                        }
            result["runs"][name] = {**head, "metrics": details, "timings": timings(items[name])}
        for pair in args.identical:
            a, b = pair.split("=", 1)
            x, y = items[a], items[b]
            keys = x.keys() | y.keys()
            result["identical"].append(
                {
                    "a": a,
                    "b": b,
                    "n_a": len(x),
                    "n_b": len(y),
                    "det_hash_equal": sum(k in x and k in y and x[k][0] == y[k][0] for k in keys),
                    "stages_equal": sum(k in x and k in y and x[k][1] == y[k][1] for k in keys),
                }
            )
        for pair in args.compare:
            a, b = pair.split("=", 1)
            for metric in METRICS:
                for budget in BUDGETS:
                    for theta in THETAS:
                        row: dict[str, Any] = {
                            "a": a,
                            "b": b,
                            "metric": metric,
                            "budget": budget,
                            "theta": theta,
                        }
                        try:
                            c = await compare_runs(
                                pool, ids[a], ids[b], metric=metric, budget=budget, theta=theta
                            )
                        except ServiceError as exc:
                            row["refused"] = f"{exc.code}: {exc.message}"
                        else:
                            for k in (
                                "n",
                                "mean_a",
                                "mean_b",
                                "mean_diff",
                                "interval",
                                "verdict",
                                "wins",
                                "losses",
                                "ties",
                                "mcnemar",
                                "excluded",
                                "splits",
                            ):
                                row[k] = c[k]
                            row["changed"] = {
                                q["question_id"]: q["diff"] for q in c["questions"] if q["diff"]
                            }
                        result["compare"].append(row)
        if args.bias:
            result["bias"] = await bias(pool, args.bias, ids, args.bias_by)
        if args.ranks:
            result["ranks"] = {
                name: await ranks(pool, args.ranks, rid) for name, rid in ids.items()
            }
        if args.check_queries:
            result["query_embeddings"] = await check_queries(pool, args.check_queries)
        print(json.dumps(result, indent=1, default=str))
    finally:
        await pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="append", default=[])
    parser.add_argument("--identical", action="append", default=[])
    parser.add_argument("--compare", action="append", default=[])
    parser.add_argument("--check-queries", type=Path)
    parser.add_argument("--bias", type=Path)
    parser.add_argument("--bias-by", choices=("edited", "paraphrased"), default="edited")
    parser.add_argument("--ranks", type=Path)
    asyncio.run(main(parser.parse_args()))
