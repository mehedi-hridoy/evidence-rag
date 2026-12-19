"""The one verification path shared by chat and evaluation runs (design: answer-eval-runs)."""

import asyncio
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from evidencerag.adapters.storage import generations as gen_repo
from evidencerag.core.verification import build_claims
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.trace import VerifyStage
from evidencerag.domain.verification import LlmCallRecord, Verdict, Verifier
from evidencerag.services.errors import VerifierUnavailable

logger = logging.getLogger(__name__)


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
    log_extra: Mapping[str, str] | None = None,
) -> VerifyResult:
    """Verify ``text`` against ``chunks``. Raises ``VerifierUnavailable`` on timeout or exception
    (building the claims included); cancellation propagates unchanged.

    No claims (no chunks, empty text, or an abstain phrase, which ``build_claims`` drops):
    claims=0, no verdicts, no call, and the verifier is not invoked. ``log_extra`` goes on the
    warnings (chat passes the generation id).
    """
    extra = dict(log_extra or {})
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

    try:
        claims = [] if not chunks or not text else build_claims(text, chunks)
        if not claims:
            return VerifyResult(stage=stage(0), verdicts=(), call=None)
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
