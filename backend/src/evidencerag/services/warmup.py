"""Best-effort startup warm-up: load the query embedder, prime the LLM, load the verifiers."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

from evidencerag.core.context import system_prompt
from evidencerag.core.embedding import Embedder
from evidencerag.core.llm import LLMClient, LLMError, LLMTimeoutError, Message
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, Verifier

logger = logging.getLogger(__name__)

_QUESTION = "What is this?"  # English: picks the English system prompt
_LLM_DEADLINE_S = 120.0  # for the whole LLM warm-up: attempts and waits
# Waits between LLM attempts while the runtime is still coming up.
_LLM_RETRY_DELAYS_S = (2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0)


async def warm_up(
    embedder: Embedder,
    llm: LLMClient | None,
    model: str,
    verifiers: Sequence[Verifier] = (),
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Never raises (except cancellation); each step fails on its own. ``llm=None`` skips the
    completion. Nothing is recorded in ``llm_calls``."""
    started = time.perf_counter()
    try:
        await embedder.embed("query", [_QUESTION])
        logger.info("embedder warm-up took %.0f ms", (time.perf_counter() - started) * 1000)
    except Exception:
        logger.warning("embedder warm-up failed", exc_info=True)
    if llm is not None:
        await _warm_llm(llm, model, sleep)
    for verifier in verifiers:
        await _warm_verifier(verifier)


async def _warm_llm(llm: LLMClient, model: str, sleep: Callable[[float], Awaitable[None]]) -> None:
    """The completion sends the real chat system prompt, so the model is resident and the
    runtime can reuse that prefix for the first question. Retryable failures are retried, except
    timeouts: the request reached a slow runtime, and repeating it only adds load."""
    started = time.perf_counter()
    messages = [
        Message(role="system", content=system_prompt(_QUESTION)),
        Message(role="user", content=_QUESTION),
    ]
    delays = iter(_LLM_RETRY_DELAYS_S)
    try:
        async with asyncio.timeout(_LLM_DEADLINE_S):
            while True:
                try:
                    await llm.complete(messages, model, temperature=0.0, max_tokens=1)
                except Exception as exc:
                    delay = next(delays, None) if _is_retryable(exc) else None
                    if delay is None:
                        logger.warning("LLM warm-up failed", exc_info=True)
                        return
                    logger.info("LLM not ready; warm-up retries in %.0f s", delay)
                    await sleep(delay)
                else:
                    logger.info("LLM warm-up took %.0f ms", (time.perf_counter() - started) * 1000)
                    return
    except TimeoutError:
        logger.warning("LLM warm-up gave up after %.0f s", _LLM_DEADLINE_S)


def _is_retryable(exc: Exception) -> bool:
    return isinstance(exc, LLMError) and exc.retryable and not isinstance(exc, LLMTimeoutError)


async def _warm_verifier(verifier: Verifier) -> None:
    """Load a local verifier model with one dummy claim: the first load would otherwise count
    against the chat verify timeout. The ``llm`` verifier has no model of its own to load."""
    if verifier.name == "llm":
        return
    chunk_id = ChunkId(UUID(int=0))
    claim = Claim(sentence_idx=0, text="Water is wet.", cited=(chunk_id,), marker_count=1)
    started = time.perf_counter()
    try:
        await verifier.verify([claim], {chunk_id: "Water is wet."})
        logger.info(
            "%s verifier warm-up took %.0f ms",
            verifier.name,
            (time.perf_counter() - started) * 1000,
        )
    except Exception:
        logger.warning("%s verifier warm-up failed", verifier.name, exc_info=True)
