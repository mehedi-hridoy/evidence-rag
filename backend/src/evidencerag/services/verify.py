"""The one verification path shared by chat and evaluation runs (design: answer-eval-runs)."""

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass

from evidencerag.adapters.storage import generations as gen_repo
from evidencerag.core.verification import build_claims
from evidencerag.domain.answer import is_abstention
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.trace import VerifyStage
from evidencerag.domain.verification import LlmCallRecord, Verdict, Verifier

logger = logging.getLogger(__name__)


class VerifierUnavailable(Exception):
    """The verifier timed out or raised. Never raised for a parse error (see ``VerifyResult``)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyResult:
    """``verdicts`` is None exactly when ``error`` is set (for example ``parse_error``); the
    ``call`` is still returned then, so the spend is recorded."""

    stage: VerifyStage
    verdicts: tuple[Verdict, ...] | None
    call: LlmCallRecord | None
    error: str | None = None


async def verify_answer(
    verifier: Verifier,
    text: str,
    chunks: Sequence[ContextChunk],
    *,
    timeout_s: float,
    skip_abstention: bool = False,
    generation_id: str | None = None,
) -> VerifyResult:
    """Verify ``text`` against ``chunks``. Raises ``VerifierUnavailable`` on timeout or exception;
    cancellation propagates unchanged.

    No chunks or empty text: claims=0, no verdicts, no call, the verifier is not invoked.
    ``skip_abstention`` extends that to an abstain phrase. Chat leaves it False so its SSE
    sentences stay as they were (the abstain sentence is reported ``uncited``); eval sets it.
    """
    extra = {"generation_id": generation_id}
    started = time.perf_counter()
    identity = verifier.identity
    model = identity.get("model")
    revision = identity.get("revision")

    def stage(claims: int) -> VerifyStage:
        return VerifyStage(
            verifier=verifier.name,
            ms=(time.perf_counter() - started) * 1000.0,
            claims=claims,
            model=None if model is None else str(model),
            revision=None if revision is None else str(revision),
        )

    if not chunks or not text or (skip_abstention and is_abstention(text)):
        return VerifyResult(stage=stage(0), verdicts=(), call=None)
    claims = build_claims(text, chunks)
    try:
        async with asyncio.timeout(timeout_s):
            outcome = await verifier.verify(claims, {c.chunk_id: c.text for c in chunks})
    except TimeoutError as exc:
        logger.warning("claim verification timed out", extra=extra)
        raise VerifierUnavailable("timeout") from exc
    except asyncio.CancelledError:
        logger.warning("claim verification cancelled", extra=extra)
        raise
    except Exception as exc:
        logger.exception("claim verification failed", extra=extra)
        raise VerifierUnavailable("error") from exc
    if outcome.error is not None:
        logger.warning("claim verification failed: %s", outcome.error, extra=extra)
    return VerifyResult(
        stage=stage(len(claims)), verdicts=outcome.verdicts, call=outcome.call, error=outcome.error
    )


def to_llm_call(record: LlmCallRecord, provider: str) -> gen_repo.LlmCall:
    """Map a verifier's call record to the ``llm_calls`` row (chat and eval both write it)."""
    return gen_repo.LlmCall(
        stage=record.stage,
        provider=provider,
        model=record.model,
        prompt_hash=record.prompt_hash,
        input_tokens=record.input_tokens,
        output_tokens=record.output_tokens,
        first_token_ms=None,
        ms=record.ms,
        cost_usd=record.cost_usd,
        cache_hit=record.cache_hit,
    )
