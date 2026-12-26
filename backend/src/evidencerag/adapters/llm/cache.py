"""Response cache wrapper keyed by the canonical JSON of the request (PLT-1)."""

from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import replace
from typing import Any, Protocol

import structlog

from evidencerag.core.llm import Completion, Delta, LLMClient, Message, Usage
from evidencerag.domain import answer
from evidencerag.domain.canonical import canonical_json, sha256_hex

log = structlog.get_logger("evidencerag.llm")


class LLMCacheStore(Protocol):
    async def get(self, key: str) -> Completion | None: ...

    async def put(self, key: str, request: Any, response: Completion) -> None: ...


def request_key(
    messages: list[Message],
    model: str,
    temperature: float,
    max_tokens: int | None,
    seed: int | None,
    namespace: str = "",
    response_format: dict[str, Any] | None = None,
    reasoning_effort: str | None = None,
) -> tuple[str, dict[str, Any]]:
    request: dict[str, Any] = {
        "v": 1,
        "namespace": namespace,
        "model": model,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "seed": seed,
    }
    # Added only when set, so keys of requests made before these fields existed stay valid.
    if response_format is not None:
        request["response_format"] = response_format
    if reasoning_effort is not None:
        request["reasoning_effort"] = reasoning_effort
    return sha256_hex(canonical_json(request)), request


class CachedLLMClient:
    """Serves repeats from the store. Streams are cached only when they finish normally;
    a hit replays the text as a single delta."""

    def __init__(
        self,
        inner: LLMClient,
        store: LLMCacheStore,
        namespace: str = "",
        reasoning_effort: str | None = None,
        send_seed: bool = True,
    ) -> None:
        self._inner = inner
        self._store = store
        self._ns = namespace
        self._effort = reasoning_effort  # what the inner client sends; part of the key
        self._send_seed = send_seed  # likewise

    @property
    def namespace(self) -> str:
        return self._ns

    def with_namespace_suffix(self, suffix: str) -> "CachedLLMClient":
        """Same inner client and store under ``<namespace>|<suffix>`` (variance repeats)."""
        ns = f"{self._ns}|{suffix}" if self._ns else suffix
        return CachedLLMClient(self._inner, self._store, ns, self._effort, self._send_seed)

    async def _get(self, key: str) -> Completion | None:
        try:
            return await self._store.get(key)
        except Exception:
            log.warning("llm.cache_get_failed", exc_info=True)
            return None

    async def _put(self, key: str, req: Any, result: Completion) -> None:
        if result.finish_reason is None:  # never cache a partial answer
            return
        try:
            await self._store.put(key, req, result)
        except Exception:
            log.warning("llm.cache_put_failed", exc_info=True)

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
        seed = answer.LLM_SEED if seed is None else seed  # the value sent is the value keyed
        key, req = request_key(
            messages,
            model,
            temperature,
            max_tokens,
            seed if self._send_seed else None,
            self._ns,
            response_format,
            self._effort,
        )
        hit = await self._get(key)
        if hit is not None:
            return replace(hit, cache_hit=True, cost_usd=0.0)
        result = await self._inner.complete(
            messages,
            model,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            response_format=response_format,
        )
        await self._put(key, req, result)
        return result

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
        seed = answer.LLM_SEED if seed is None else seed  # the value sent is the value keyed
        key, req = request_key(
            messages,
            model,
            temperature,
            max_tokens,
            seed if self._send_seed else None,
            self._ns,
            response_format,
            self._effort,
        )
        hit = await self._get(key)
        if hit is not None:
            unseeded = not self._send_seed
            yield Delta(text=hit.text, unseeded=unseeded)
            yield Delta(
                finish_reason=hit.finish_reason,
                usage=hit.usage,
                cost_usd=0.0,
                cache_hit=True,
                unseeded=unseeded,
            )
            return
        parts: list[str] = []
        usage: Usage | None = None
        finish: str | None = None
        cost: float | None = None
        async with aclosing(
            self._inner.stream(
                messages,
                model,
                temperature=temperature,
                max_tokens=max_tokens,
                seed=seed,
                response_format=response_format,
            )
        ) as inner:
            async for d in inner:
                parts.append(d.text)
                usage = d.usage or usage
                finish = d.finish_reason or finish
                cost = d.cost_usd if d.cost_usd is not None else cost
                yield d
        await self._put(key, req, Completion("".join(parts), model, usage, finish, cost))
