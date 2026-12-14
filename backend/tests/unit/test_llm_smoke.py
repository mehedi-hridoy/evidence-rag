"""Smoke tests against the real local runtime (ADR-0041). Marker ``llm``: skipped by default.

EVIDENCERAG_LLM_BASE_URL=http://127.0.0.1:11434/v1 uv run pytest -m llm tests/unit/test_llm_smoke.py
"""

import asyncio
import json
import os
import re

import pytest

from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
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
