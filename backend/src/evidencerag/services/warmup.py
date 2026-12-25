"""Best-effort startup warm-up: load the query embedder and prime the LLM."""

import logging
import time

from evidencerag.core.context import system_prompt
from evidencerag.core.embedding import Embedder
from evidencerag.core.llm import LLMClient, Message

logger = logging.getLogger(__name__)

_QUESTION = "What is this?"  # English: picks the English system prompt


async def warm_up(embedder: Embedder, llm: LLMClient | None, model: str) -> None:
    """Never raises (except cancellation); each step fails on its own. ``llm=None`` skips the
    completion. Nothing is recorded in ``llm_calls``.

    The completion sends the real chat system prompt, so the model is resident and the runtime
    can reuse that prefix for the first question.
    """
    started = time.perf_counter()
    try:
        await embedder.embed("query", [_QUESTION])
        logger.info("embedder warm-up took %.0f ms", (time.perf_counter() - started) * 1000)
    except Exception:
        logger.warning("embedder warm-up failed", exc_info=True)
    if llm is None:
        return
    started = time.perf_counter()
    try:
        await llm.complete(
            [
                Message(role="system", content=system_prompt(_QUESTION)),
                Message(role="user", content=_QUESTION),
            ],
            model,
            temperature=0.0,
            max_tokens=1,
        )
        logger.info("LLM warm-up took %.0f ms", (time.perf_counter() - started) * 1000)
    except Exception:
        logger.warning("LLM warm-up failed", exc_info=True)
