"""JSON validity of a judge/verifier model on the three structured prompts (#141, ADR-0042).

    python scripts/bakeoff/judge_validity.py --model erag-gemma4-e4b-q4km \
        --answers results-single-phrase/erag-qwen3.5-4b-q4km.jsonl --items 7 --out /tmp/x.jsonl

For each chosen answerable, non-abstained generator answer (``--answers`` is a bake-off result
file) it makes one call per prompt: correctness judge, faithfulness judge, and the #123 claim
verifier, all with the production prompt, response_format and parser. Valid = the strict parser
accepts the reply. One model, foreground, 3 x ``--items`` calls.
"""

import argparse
import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.core import judges as j
from evidencerag.core.llm import LLMError, Message
from evidencerag.core.verification import build_claims
from evidencerag.core.verification_llm import (
    VERIFY_RESPONSE_FORMAT,
    VerifyParseError,
    build_verify_prompt,
    parse_verify_response,
)
from evidencerag.domain.answer import LLM_SEED, is_abstention
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.retrieval import ContextChunk

HERE = Path(__file__).resolve().parent


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def pick(questions: dict[str, dict[str, Any]], answers: list[dict[str, Any]], n: int) -> list[Any]:
    """Alternate EN and BN items so both languages are covered."""
    ok = [
        a
        for a in answers
        if a["answerable"] and not is_abstention(a["text"]) and not a.get("error") and a["text"]
    ]
    en = [a for a in ok if a["lang"] == "en"]
    bn = [a for a in ok if a["lang"] == "bn"]
    out: list[dict[str, Any]] = []
    while len(out) < n and (en or bn):
        for pool in (en, bn):
            if pool and len(out) < n:
                out.append(pool.pop(0))
    return out


async def call(
    llm: OpenAICompatClient, model: str, msgs: tuple[Message, ...], fmt: dict[str, Any], max_t: int
) -> tuple[str, str | None, float]:
    t0 = time.perf_counter()
    done = await llm.complete(
        list(msgs), model, temperature=0.0, max_tokens=max_t, seed=LLM_SEED, response_format=fmt
    )
    return done.text, done.finish_reason, time.perf_counter() - t0


async def main(args: argparse.Namespace) -> None:
    questions = {q["id"]: q for q in load(HERE / "questions.jsonl")}
    chosen = pick(questions, load(Path(args.answers)), args.items)
    llm = OpenAICompatClient(
        "http://127.0.0.1:11434/v1",
        "ollama",
        first_token_timeout_s=600,
        timeout=__import__("httpx").Timeout(connect=5, read=600, write=10, pool=5),
        reasoning_effort="none",
    )
    rows: list[dict[str, Any]] = []
    try:
        for a in chosen:
            q = questions[a["id"]]
            ctx = [
                ContextChunk(
                    marker=c["marker"],
                    chunk_id=ChunkId(uuid.uuid4()),
                    document_id=DocumentId(uuid.UUID(int=0)),
                    filename=c["source"],
                    heading_path=(),
                    start=0,
                    end=len(c["text"]),
                    token_count=0,
                    rank=i,
                    score=0.0,
                    text=c["text"],
                )
                for i, c in enumerate(q["contexts"], 1)
            ]
            claims = build_claims(a["text"], ctx)
            texts = {c.chunk_id: c.text for c in ctx}
            jobs: list[tuple[str, tuple[Message, ...], dict[str, Any], int]] = [
                (
                    "correctness",
                    j.build_correctness_prompt(a["question"], a["expected"], a["text"]),
                    j.CORRECTNESS_RESPONSE_FORMAT,
                    64,
                ),
                (
                    "faithfulness",
                    j.build_faithfulness_prompt(a["text"], [(c.marker, c.text) for c in ctx]),
                    j.FAITHFULNESS_RESPONSE_FORMAT,
                    64,
                ),
                (
                    "verifier",
                    build_verify_prompt(claims, list(texts), texts),
                    VERIFY_RESPONSE_FORMAT,
                    2048,
                ),
            ]
            for name, msgs, fmt, max_t in jobs:
                row: dict[str, Any] = {"id": a["id"], "lang": a["lang"], "prompt": name}
                try:
                    text, finish, secs = await call(llm, args.model, msgs, fmt, max_t)
                    row |= {"reply": text, "finish": finish, "secs": round(secs, 1)}
                    try:
                        if name == "correctness":
                            row["value"] = j.parse_correctness_response(text)
                        elif name == "faithfulness":
                            row["value"] = j.parse_faithfulness_response(text)
                        else:
                            parse_verify_response(text, claims, list(texts))
                        row["valid"] = finish != "length"
                    except (j.JudgeParseError, VerifyParseError) as exc:
                        row |= {"valid": False, "parse_error": str(exc)}
                except LLMError as exc:
                    row |= {"valid": False, "error": f"{exc.code}"}
                rows.append(row)
                print(row["id"], name, row.get("valid"), row.get("secs"), flush=True)
                Path(args.out).write_text(
                    "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                    encoding="utf-8",
                )
    finally:
        await llm.aclose()
    for name in ("correctness", "faithfulness", "verifier"):
        sub = [r for r in rows if r["prompt"] == name]
        print(f"{name}: valid {sum(bool(r['valid']) for r in sub)}/{len(sub)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--items", type=int, default=7)
    ap.add_argument("--out", required=True)
    asyncio.run(main(ap.parse_args()))
