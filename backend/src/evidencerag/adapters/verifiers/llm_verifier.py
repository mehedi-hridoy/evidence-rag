"""LLM claim verifier: exactly one cached call per answer (ADR-0040 §5)."""

import time
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from evidencerag.core.llm import LLMClient
from evidencerag.core.verification_llm import (
    VERIFY_PROMPT_VERSION,
    VERIFY_RESPONSE_FORMAT,
    VerifyParseError,
    build_verify_prompt,
    parse_verify_response,
)
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, LlmCallRecord, Verdict, VerifyOutcome

MAX_TOKENS = 2048


class LlmVerifier:
    """Pass a ``CachedLLMClient`` so repeats are replayed. No retry: it would hit the same cache
    entry and get the same reply."""

    name = "llm"

    def __init__(self, llm: LLMClient, model: str) -> None:
        self._llm = llm
        self._model = model
        self.identity: Mapping[str, Any] = MappingProxyType(
            {
                "verifier": "llm",
                "model": model,
                "revision": None,
                "prompt_version": VERIFY_PROMPT_VERSION,
            }
        )

    async def verify(
        self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]
    ) -> VerifyOutcome:
        uncited = [
            Verdict(sentence_idx=c.sentence_idx, verdict="uncited", start=c.start, end=c.end)
            for c in claims
            if c.marker_count == 0
        ]
        if len(uncited) == len(claims):  # nothing cited, or an abstention: no call
            return VerifyOutcome(verdicts=tuple(uncited))
        chunk_ids = list(chunks_by_id)
        messages = build_verify_prompt(claims, chunk_ids, chunks_by_id)
        started = time.perf_counter()
        done = await self._llm.complete(
            list(messages),
            self._model,
            temperature=0.0,
            max_tokens=MAX_TOKENS,
            response_format=VERIFY_RESPONSE_FORMAT,
        )
        usage = done.usage
        call = LlmCallRecord(
            stage="verify",
            model=self._model,
            prompt_hash=sha256_hex(
                canonical_json(
                    {
                        "model": self._model,
                        "messages": [{"role": m.role, "content": m.content} for m in messages],
                    }
                )
            ),
            input_tokens=None if usage is None else usage.prompt_tokens,
            output_tokens=None if usage is None else usage.completion_tokens,
            ms=(time.perf_counter() - started) * 1000.0,
            cost_usd=done.cost_usd,
            cache_hit=done.cache_hit,
        )
        try:
            judged = parse_verify_response(done.text, claims, chunk_ids)
        except VerifyParseError:
            return VerifyOutcome(verdicts=None, error="parse_error", call=call)
        merged = sorted([*judged, *uncited], key=lambda v: v.sentence_idx)
        return VerifyOutcome(verdicts=tuple(merged), call=call)
