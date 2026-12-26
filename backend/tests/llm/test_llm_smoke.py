"""Smoke tests against the real local runtime (ADR-0041). Marker ``llm``: skipped by default.

EVIDENCERAG_LLM_BASE_URL=http://127.0.0.1:11434/v1 uv run pytest -m llm tests/llm/test_llm_smoke.py
"""

import asyncio
import json
import os
import re

import httpx
import pytest

from evidencerag.adapters.llm.openai_compat import OpenAICompatClient, build_body
from evidencerag.core.llm import Message

pytestmark = pytest.mark.llm

BASE_URL = os.environ.get("EVIDENCERAG_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
MODEL = os.environ.get("EVIDENCERAG_LLM_MODEL", "erag-qwen3.5-4b-q4km")
CONTEXT = "[c1] The Nile is about 6,650 km long.\n[c2] Mount Everest is 8,849 m high."


def _client() -> OpenAICompatClient:
    return OpenAICompatClient(
        BASE_URL,
        "ollama",
        first_token_timeout_s=180.0,
        reasoning_effort="none",
        max_retries=0,
    )


def test_generator_answers_with_marker_and_no_reasoning() -> None:
    messages = [
        Message(
            "system",
            "Answer only from the context. Cite sources as [cN]. Reply in one short sentence.",
        ),
        Message("user", f"Context:\n{CONTEXT}\n\nQuestion: How long is the Nile?"),
    ]

    async def go() -> str:
        c = _client()
        try:
            return (await c.complete(messages, MODEL, max_tokens=80)).text
        finally:
            await c.aclose()

    text = asyncio.run(go())
    assert re.search(r"\[c1\]", text), text
    assert "thinking" not in text.lower() and "<think>" not in text


def test_raw_response_has_no_reasoning_and_few_tokens() -> None:
    """The adapter reads only ``delta.content``, so thinking is checked on the raw HTTP body."""
    messages = [Message("user", "Reply with one short sentence: what colour is the sky?")]
    body = build_body(messages, MODEL, max_tokens=200, reasoning_effort="none", stream=False)
    resp = httpx.post(
        f"{BASE_URL}/chat/completions",
        json=body,
        headers={"Authorization": "Bearer ollama"},
        timeout=httpx.Timeout(300.0),
    )
    resp.raise_for_status()
    data = resp.json()
    message = data["choices"][0]["message"]
    assert message["content"].strip()
    assert "reasoning" not in message and "reasoning_content" not in message, message.keys()
    assert not message.get("reasoning") and not message.get("reasoning_content")
    assert data["usage"]["completion_tokens"] < 40, data["usage"]


def test_json_schema_response_is_valid() -> None:
    schema = {
        "type": "object",
        "properties": {"verdict": {"type": "string", "enum": ["yes", "no"]}},
        "required": ["verdict"],
        "additionalProperties": False,
    }
    fmt = {"type": "json_schema", "json_schema": {"name": "v", "schema": schema, "strict": True}}
    messages = [Message("user", "Is the Nile a river? Answer as JSON.")]

    async def go() -> str:
        c = _client()
        try:
            return (await c.complete(messages, MODEL, max_tokens=40, response_format=fmt)).text
        finally:
            await c.aclose()

    obj = json.loads(asyncio.run(go()))
    assert set(obj) == {"verdict"} and obj["verdict"] in {"yes", "no"}


def test_llm_verifier_judges_supported_and_unsupported() -> None:
    from uuid import UUID

    from evidencerag.adapters.verifiers.llm_verifier import LlmVerifier
    from evidencerag.domain.ids import ChunkId
    from evidencerag.domain.verification import Claim

    a, b = ChunkId(UUID(int=1)), ChunkId(UUID(int=2))
    texts = {a: "The Nile is about 6,650 km long.", b: "Mount Everest is 8,849 m high."}
    claims = [
        Claim(sentence_idx=0, text="The Nile is about 6,650 km long.", cited=(a,), marker_count=1),
        Claim(sentence_idx=1, text="The Moon is made of cheese.", cited=(b,), marker_count=1),
    ]

    async def go():  # type: ignore[no-untyped-def]
        c = _client()
        try:
            return await LlmVerifier(c, MODEL).verify(claims, texts)
        finally:
            await c.aclose()

    out = asyncio.run(go())
    assert out.error is None and out.verdicts is not None, out
    assert [v.verdict for v in out.verdicts] == ["supported", "unsupported"]
