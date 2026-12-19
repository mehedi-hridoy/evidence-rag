"""Deterministic LLM for tests and key-less runs (ADR-0032 §8).

Without a fixed ``answer`` it reads the ``[cN]`` context blocks from the prompt and, for each
of the first two, emits the block's first sentence (at most 25 words) followed by `` [cN].``,
word by word. With no blocks it emits the abstain phrase. ``fail_after_tokens`` raises
``failure`` once that many text deltas were yielded.
"""

import asyncio
import re
from collections.abc import AsyncGenerator
from typing import Any

from evidencerag.core.llm import Completion, Delta, LLMError, LLMProviderError, Message, Usage
from evidencerag.core.rewrite import REWRITE_SYSTEM_PROMPT
from evidencerag.domain.answer import ABSTAIN_PHRASE

_BLOCK = re.compile(r"^\s*\[c(\d+)\][:\s]*(.+)$", re.MULTILINE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


def _rewrite_from_prompt(messages: list[Message]) -> str | None:
    """Deterministic rewrite for the ADR-015 prompt: the latest earlier user turn, then the
    follow-up. None when ``messages`` is not a rewrite prompt."""
    if not messages or messages[0].content != REWRITE_SYSTEM_PROMPT:
        return None
    body = messages[-1].content
    follow = body.rsplit("Follow-up question:", 1)[-1].split("\n\nStandalone query:")[0].strip()
    users = re.findall(r"^user: (.*)$", body.split("\n\nFollow-up question:")[0], re.MULTILINE)
    return f"{users[-1]} {follow}" if users else follow


def _answer_from_prompt(messages: list[Message]) -> str:
    text = "\n".join(m.content for m in messages)
    parts: list[str] = []
    for m in list(_BLOCK.finditer(text))[:2]:
        sentence = _SENTENCE_END.split(m.group(2).strip(), maxsplit=1)[0]
        words = sentence.split()[:25]
        if not words:
            continue
        parts.append(" ".join(words).rstrip(".!?") + f" [c{m.group(1)}].")
    return " ".join(parts) if parts else ABSTAIN_PHRASE


class FakeLLMClient:
    def __init__(
        self,
        answer: str | None = None,
        delay_s: float = 0.0,
        fail_after_tokens: int | None = None,
        failure: LLMError | None = None,
        finish_reason: str = "stop",
        rewrite_failure: LLMError | None = None,
    ) -> None:
        self._rewrite_failure = rewrite_failure
        self._finish = finish_reason
        self._answer = answer
        self._delay = delay_s
        self._fail_after = fail_after_tokens
        self._failure = failure or LLMProviderError("injected failure")
        self.calls = 0

    async def stream(
        self,
        messages: list[Message],
        model: str,
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        seed: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> AsyncGenerator[Delta, None]:
        self.calls += 1
        answer = self._answer if self._answer is not None else _answer_from_prompt(messages)
        tokens = re.findall(r"\S+\s*", answer)
        for i, tok in enumerate(tokens):
            if self._fail_after is not None and i >= self._fail_after:
                raise self._failure
            if self._delay:
                await asyncio.sleep(self._delay)
            yield Delta(text=tok)
        if self._fail_after is not None and self._fail_after >= len(tokens):
            raise self._failure
        n_prompt = sum(len(m.content.split()) for m in messages)
        yield Delta(finish_reason=self._finish, usage=Usage(n_prompt, len(tokens)), cost_usd=0.0)

    async def complete(
        self,
        messages: list[Message],
        model: str,
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        seed: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> Completion:
        rewrite = _rewrite_from_prompt(messages)
        if rewrite is not None:  # non-streaming rewrite call (ADR-015)
            self.calls += 1
            if self._rewrite_failure is not None:
                raise self._rewrite_failure
            n_prompt = sum(len(m.content.split()) for m in messages)
            return Completion(rewrite, model, Usage(n_prompt, len(rewrite.split())), "stop", 0.0)
        parts: list[str] = []
        usage: Usage | None = None
        async for d in self.stream(messages, model):
            parts.append(d.text)
            usage = d.usage or usage
        return Completion("".join(parts), model, usage, self._finish)
