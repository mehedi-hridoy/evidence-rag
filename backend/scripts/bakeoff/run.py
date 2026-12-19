"""Bake-off runner (#137): one model x every question, resumable, one foreground command.

    python scripts/bakeoff/run.py --model erag-qwen3.5-4b-q4km [--ids en-01,bn-01] [--path adapter]

Results append to ``<out>/<model>.jsonl``, one row per item; items already in the file are
skipped, so Ctrl-C and rerun is safe. The prompt is the chat prompt (``render_prompt``), the
sampling is the chat sampling (temperature 0, seed 42, thinking off, num_thread 4).

``--path native`` (default) calls Ollama's ``/api/chat`` for the native timings (prompt and decode
tok/s). ``--path adapter`` goes through the project's ``OpenAICompatClient`` (``/v1``), the exact
chat code path, and records only client-side timings and usage.
"""

import argparse
import asyncio
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from _compat import apply_prompt_variant, is_abstention, text_language

from evidencerag.adapters.llm.openai_compat import DEFAULT_TIMEOUT, OpenAICompatClient
from evidencerag.core.context import render_prompt
from evidencerag.core.llm import Message
from evidencerag.domain.answer import LLM_SEED
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.retrieval import ContextChunk

HERE = Path(__file__).resolve().parent
MARKER = re.compile(r"\[c(\d+)\]")
NIL = uuid.UUID(int=0)


PROMPT_VARIANT = os.environ.get("BAKEOFF_PROMPT", "project")


def build_messages(item: dict[str, Any]) -> tuple[Message, ...]:
    chunks = [
        ContextChunk(
            marker=c["marker"],
            chunk_id=ChunkId(NIL),
            document_id=DocumentId(NIL),
            filename=c["source"],
            heading_path=(),
            start=0,
            end=len(c["text"]),
            token_count=0,
            rank=i,
            score=0.0,
            text=c["text"],
        )
        for i, c in enumerate(item["contexts"], 1)
    ]
    return apply_prompt_variant(render_prompt([], chunks, item["question"]), PROMPT_VARIANT)


def citation_info(answer: str, n_contexts: int) -> tuple[bool, bool]:
    """(has at least one marker, every marker is c1..cN)."""
    nums = [int(m) for m in MARKER.findall(answer)]
    return bool(nums), bool(nums) and all(1 <= n <= n_contexts for n in nums)


async def generate_native(
    http: httpx.AsyncClient, model: str, messages: tuple[Message, ...], args: argparse.Namespace
) -> dict[str, Any]:
    body = {
        "model": model,
        "stream": True,
        "think": False,
        "keep_alive": "30m",
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "options": {
            "temperature": 0,
            "seed": LLM_SEED,
            "num_thread": args.num_thread,
            "num_predict": args.max_tokens,
            "num_ctx": args.num_ctx,
        },
    }
    started = time.perf_counter()
    first: float | None = None
    parts: list[str] = []
    thinking = False
    final: dict[str, Any] = {}
    async with http.stream("POST", "/api/chat", json=body) as resp:
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if not line:
                continue
            obj = json.loads(line)
            msg = obj.get("message") or {}
            if msg.get("thinking"):
                thinking = True
            if msg.get("content"):
                if first is None:
                    first = time.perf_counter()
                parts.append(msg["content"])
            if obj.get("done"):
                final = obj
    total = time.perf_counter() - started
    # A stream that ends without Ollama's final `done` message is cut off: not an answer.
    error = None if final else "truncated_stream"

    def ns(key: str) -> float:
        return float(final.get(key) or 0) / 1e9

    pe, ev = ns("prompt_eval_duration"), ns("eval_duration")
    return {
        "error": error,
        "text": "".join(parts),
        "thinking_seen": thinking,
        "finish_reason": final.get("done_reason"),
        "prompt_tokens": final.get("prompt_eval_count"),
        "completion_tokens": final.get("eval_count"),
        "prompt_tok_s": round(final["prompt_eval_count"] / pe, 2)
        if pe and final.get("prompt_eval_count")
        else None,
        "decode_tok_s": round(final["eval_count"] / ev, 2)
        if ev and final.get("eval_count")
        else None,
        "load_s": round(ns("load_duration"), 3),
        "first_token_s": round(first - started, 3) if first else None,
        "total_s": round(total, 3),
    }


async def generate_adapter(
    client: OpenAICompatClient, model: str, messages: tuple[Message, ...], args: argparse.Namespace
) -> dict[str, Any]:
    started = time.perf_counter()
    first: float | None = None
    parts: list[str] = []
    usage = None
    finish = None
    async for d in client.stream(
        list(messages), model, temperature=0.0, max_tokens=args.max_tokens, seed=LLM_SEED
    ):
        if d.text and first is None:
            first = time.perf_counter()
        parts.append(d.text)
        usage = d.usage or usage
        finish = d.finish_reason or finish
    total = time.perf_counter() - started
    ctok = usage.completion_tokens if usage else None
    decode_s = total - (first - started) if first else None
    return {
        "error": None if finish else "truncated_stream",
        "text": "".join(parts),
        "thinking_seen": False,
        "finish_reason": finish,
        "prompt_tokens": usage.prompt_tokens if usage else None,
        "completion_tokens": ctok,
        "prompt_tok_s": None,  # not exposed by /v1
        "decode_tok_s": round(ctok / decode_s, 2) if ctok and decode_s else None,
        "load_s": None,
        "first_token_s": round(first - started, 3) if first else None,
        "total_s": round(total, 3),
    }


def score(item: dict[str, Any], gen: dict[str, Any]) -> dict[str, Any]:
    text = gen["text"].strip()
    has_marker, valid_marker = citation_info(text, len(item["contexts"]))
    stripped = MARKER.sub("", text)
    return {
        "abstained": is_abstention(text),
        "has_marker": has_marker,
        "valid_markers": valid_marker,
        "answer_language": text_language(stripped),
        "language_match": text_language(stripped) == item["lang"],
    }


def done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    rows = (json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip())
    return {r["id"] for r in rows if not r.get("error")}  # errored rows are rerun


async def main_async(args: argparse.Namespace) -> int:
    items = [json.loads(ln) for ln in args.questions.read_text("utf-8").splitlines() if ln.strip()]
    if args.ids:
        wanted = set(args.ids.split(","))
        items = [i for i in items if i["id"] in wanted]
    out = args.out / f"{args.model}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    skip = done_ids(out)
    todo = [i for i in items if i["id"] not in skip]
    print(
        f"{args.model}: {len(todo)} to run, {len(skip & {i['id'] for i in items})} done", flush=True
    )
    if not todo:
        return 0
    timeout = httpx.Timeout(connect=10.0, read=args.timeout, write=30.0, pool=10.0)
    http = httpx.AsyncClient(base_url=args.base_url, timeout=timeout)
    client = OpenAICompatClient(
        f"{args.base_url}/v1",
        "ollama",
        timeout=httpx.Timeout(connect=10.0, read=args.timeout, write=30.0, pool=10.0)
        if args.timeout
        else DEFAULT_TIMEOUT,
        first_token_timeout_s=args.timeout,
        reasoning_effort="none",
    )
    try:
        # Warm-up (not recorded): loads the model so item 1 does not pay the load time.
        warm = (Message(role="user", content="Say OK."),)
        await generate_native(
            http, args.model, warm, argparse.Namespace(**{**vars(args), "max_tokens": 2})
        )
        for n, item in enumerate(todo, 1):
            messages = build_messages(item)
            if args.path == "native":
                gen = await generate_native(http, args.model, messages, args)
            else:
                gen = await generate_adapter(client, args.model, messages, args)
            row = {
                "id": item["id"],
                "model": args.model,
                "path": args.path,
                "prompt_variant": PROMPT_VARIANT,
                "lang": item["lang"],
                "register": item["register"],
                "cross_language": item["cross_language"],
                "answerable": item["answerable"],
                "question": item["question"],
                "expected": item["expected"],
                **gen,
                **score(item, gen),
                "correct": None,  # manual grade: fill in grades.csv
                "settings": {
                    "temperature": 0,
                    "seed": LLM_SEED,
                    "num_thread": args.num_thread,
                    "num_ctx": args.num_ctx,
                    "max_tokens": args.max_tokens,
                    "reasoning": "think=false"
                    if args.path == "native"
                    else "reasoning_effort=none",
                },
            }
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(
                f"[{n}/{len(todo)}] {item['id']} total={gen['total_s']}s ttft={gen['first_token_s']}s "  # noqa: E501
                f"decode={gen['decode_tok_s']} tok/s abstained={row['abstained']}",
                flush=True,
            )
    finally:
        await http.aclose()
        await client.aclose()
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--model", required=True, help="Ollama model name, e.g. erag-qwen3.5-4b-q4km")
    p.add_argument("--questions", type=Path, default=HERE / "questions.jsonl")
    p.add_argument("--out", type=Path, default=HERE / "results")
    p.add_argument("--ids", help="comma-separated item ids (default: all)")
    p.add_argument("--path", choices=["native", "adapter"], default="native")
    p.add_argument("--base-url", default="http://127.0.0.1:11434")
    p.add_argument("--num-thread", type=int, default=4)
    p.add_argument("--num-ctx", type=int, default=8192)
    p.add_argument("--max-tokens", type=int, default=600)
    p.add_argument("--timeout", type=float, default=600.0, help="per-read timeout, seconds")
    return asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
