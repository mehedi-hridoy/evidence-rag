"""httpx client for OpenAI-compatible ``/chat/completions`` (no vendor SDK).

Retries with exponential backoff happen only until the first token is yielded; after that
any failure is raised, never retried (PRD §6 generation errors).
"""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any

import httpx
import structlog

from evidencerag.core.llm import (
    Completion,
    Delta,
    LLMAccessError,
    LLMBadRequestError,
    LLMError,
    LLMProviderError,
    LLMRateLimitError,
    LLMTimeoutError,
    Message,
    Usage,
)
from evidencerag.domain.answer import LLM_SEED

log = structlog.get_logger("evidencerag.llm")

DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)


def _map_status(status: int) -> LLMError:
    # The body is deliberately not echoed: it can contain key fragments.
    detail = f"provider returned {status}"
    if status == 429:
        return LLMRateLimitError(detail)
    if status >= 500:
        return LLMProviderError(detail)
    if status in {401, 403, 404}:
        return LLMAccessError(detail)
    return LLMBadRequestError(detail)


def _parse_chunk(data: str) -> Delta | None:
    try:
        obj = json.loads(data)
    except json.JSONDecodeError as exc:
        raise LLMProviderError("malformed stream chunk") from exc
    if not isinstance(obj, dict):
        raise LLMProviderError("malformed stream chunk")
    if obj.get("error"):
        raise LLMProviderError("provider reported an error mid-stream")
    usage = None
    if isinstance(obj.get("usage"), dict):
        u = obj["usage"]
        usage = Usage(int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0)))
    text, finish = "", None
    choices = obj.get("choices") or []
    if choices:
        text = (choices[0].get("delta") or {}).get("content") or ""
        finish = choices[0].get("finish_reason")
    if not text and finish is None and usage is None:
        return None
    return Delta(text=text, finish_reason=finish, usage=usage)


def build_body(
    messages: list[Message],
    model: str,
    *,
    temperature: float = 0.0,
    max_tokens: int | None = None,
    seed: int | None = None,
    response_format: dict[str, Any] | None = None,
    reasoning_effort: str | None = None,
    stream: bool = True,
    send_seed: bool = True,
) -> dict[str, Any]:
    """The ``/chat/completions`` request body (also used by the live smoke test)."""
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "temperature": temperature,
        "stream": stream,
    }
    if stream:
        body["stream_options"] = {"include_usage": True}
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if send_seed:
        body["seed"] = LLM_SEED if seed is None else seed  # ADR-0041 §3
    if reasoning_effort is not None:
        body["reasoning_effort"] = reasoning_effort
    if response_format is not None:
        body["response_format"] = response_format
    return body


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: httpx.Timeout = DEFAULT_TIMEOUT,
        first_token_timeout_s: float | None = 30.0,
        max_retries: int = 3,
        backoff_base_s: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        price_per_mtok: tuple[float, float] | None = None,
        reasoning_effort: str | None = None,
        send_seed: bool = True,
    ) -> None:
        # Local runtimes send no bytes, not even headers, until the prompt is processed. httpx's
        # read timeout must therefore not fire before the first-token deadline. Between later
        # chunks ``timeout.read`` still applies, enforced in ``stream``.
        self._stall_s = timeout.read
        if timeout.read is not None and first_token_timeout_s is not None:
            timeout = httpx.Timeout(
                connect=timeout.connect,
                read=max(timeout.read, first_token_timeout_s),
                write=timeout.write,
                pool=timeout.pool,
            )
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )
        self._first_token_s = first_token_timeout_s
        self._max_retries = max_retries
        self._backoff = backoff_base_s
        self._sleep = sleep
        self._price = price_per_mtok
        self._send_seed = send_seed
        self._effort = reasoning_effort  # None for providers that reject the field

    async def aclose(self) -> None:
        await self._http.aclose()

    def _cost(self, usage: Usage | None) -> float | None:
        if usage and self._price:
            return (
                usage.prompt_tokens * self._price[0] + usage.completion_tokens * self._price[1]
            ) / 1_000_000
        return None

    def _log_usage(
        self,
        model: str,
        usage: Usage | None,
        cost: float | None,
        started: float,
        attempts: int,
        streamed: bool,
    ) -> None:
        log.info(
            "llm.call",
            model=model,
            streamed=streamed,
            attempts=attempts,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            cost_usd=cost,
            latency_ms=round((time.monotonic() - started) * 1000),
        )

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
        body = build_body(
            messages,
            model,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            response_format=response_format,
            reasoning_effort=self._effort,
            send_seed=self._send_seed,
        )
        started = time.monotonic()
        usage: Usage | None = None
        finish: str | None = None
        attempt = 0
        while True:
            attempt += 1
            yielded = False
            deadline = time.monotonic() + (self._first_token_s or 0.0)
            usage, finish = None, None
            try:
                async with self._http.stream("POST", "/chat/completions", json=body) as resp:
                    if resp.status_code != 200:
                        await resp.aread()
                        raise _map_status(resp.status_code)
                    lines = resp.aiter_lines()
                    done = False
                    while True:
                        try:
                            if yielded or self._first_token_s is None:
                                line = await asyncio.wait_for(anext(lines), self._stall_s)
                            else:
                                line = await asyncio.wait_for(
                                    anext(lines), max(0.0, deadline - time.monotonic())
                                )
                        except StopAsyncIteration:
                            break
                        except TimeoutError as exc:
                            raise LLMTimeoutError(
                                "the stream stalled"
                                if yielded
                                else "no first token before the deadline"
                            ) from exc
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            done = True
                            break
                        delta = _parse_chunk(data)
                        if delta is None:
                            continue
                        usage = delta.usage or usage
                        finish = delta.finish_reason or finish
                        if delta.text:
                            yielded = True
                            yield Delta(text=delta.text, unseeded=not self._send_seed)
                if not done and finish is None:
                    raise LLMProviderError("stream ended before completion")
                cost = self._cost(usage)
                self._log_usage(model, usage, cost, started, attempt, True)
                yield Delta(
                    finish_reason=finish,
                    usage=usage,
                    cost_usd=cost,
                    unseeded=not self._send_seed,
                )
                return
            except httpx.TimeoutException as exc:
                err: LLMError = LLMTimeoutError("provider timed out")
                err.__cause__ = exc
            except httpx.HTTPError as exc:
                err = LLMProviderError(f"connection failed: {type(exc).__name__}")
                err.__cause__ = exc
            except LLMError as exc:
                err = exc
            if yielded or not err.retryable or attempt > self._max_retries:
                log.warning("llm.failed", model=model, attempts=attempt, code=err.code)
                raise err
            await self._sleep(self._backoff * 2 ** (attempt - 1))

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
        parts: list[str] = []
        usage: Usage | None = None
        finish: str | None = None
        cost: float | None = None
        async for d in self.stream(
            messages,
            model,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            response_format=response_format,
        ):
            parts.append(d.text)
            usage = d.usage or usage
            finish = d.finish_reason or finish
            cost = d.cost_usd if d.cost_usd is not None else cost
        return Completion("".join(parts), model, usage, finish, cost)
