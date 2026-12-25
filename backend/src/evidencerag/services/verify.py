"""The one verification path shared by chat and evaluation runs (design: answer-eval-runs)."""

import asyncio
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from evidencerag.adapters.storage import generations as gen_repo
from evidencerag.core.language import text_language
from evidencerag.core.verification import build_claims
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.trace import VerifyStage
from evidencerag.domain.verification import LlmCallRecord, Verdict, Verifier
from evidencerag.services.errors import VerifierUnavailable

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyResult:
    """``verdicts`` is None exactly when ``error`` is set (for example ``parse_error``); the
    ``call`` is still returned then, so the spend is recorded. ``identity`` belongs to the
    verifier that routing chose."""

    stage: VerifyStage
    verdicts: tuple[Verdict, ...] | None
    call: LlmCallRecord | None
    identity: Mapping[str, object]
    error: str | None = None


UNSUPPORTED_LANGUAGE = "unsupported_language"


def _has_letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


async def verify_answer(
    verifier: Verifier,
    text: str,
    chunks: Sequence[ContextChunk],
    *,
    multilingual: Verifier | None = None,
    timeout_s: float,
    log_extra: Mapping[str, str] | None = None,
) -> VerifyResult:
    """Verify ``text`` against ``chunks``. Raises ``VerifierUnavailable`` on timeout or exception
    (building the claims included); cancellation propagates unchanged.

    No claims (no chunks, empty text, or an abstain phrase, which ``build_claims`` drops):
    claims=0, no verdicts, no call, and the verifier is not invoked. ``log_extra`` goes on the
    warnings (chat passes the generation id).

    Language routing (#145, ADR-0040): ``text_language`` runs on the answer and on every context
    chunk that has letters (letterless chunks, such as number tables, are ignored). Everything
    English goes to ``verifier``. Rule: any non-English text (``bn`` or ``other``) goes to
    ``multilingual`` when one is given, so the English NLI never sees it. Without ``multilingual``,
    an English-only ``verifier`` (kind ``nli``) returns ``error="unsupported_language"``; the
    language-agnostic kinds (llm, fake) are used as they are. The trace records ``language`` and
    ``context_languages`` (distinct, sorted).
    """
    extra = dict(log_extra or {})
    started = time.perf_counter()
    answer_lang = text_language(text)
    context_langs = tuple(sorted({text_language(c.text) for c in chunks if _has_letters(c.text)}))
    langs = set(context_langs)
    if _has_letters(text):
        langs.add(answer_lang)
    chosen = verifier
    unsupported = False
    if langs - {"en"}:
        if multilingual is not None:
            chosen = multilingual
        else:
            unsupported = verifier.identity.get("verifier") == "nli"
    identity = chosen.identity
    model = identity.get("model")
    revision = identity.get("revision")

    def stage(claims: int, error: str | None = None) -> VerifyStage:
        return VerifyStage(
            verifier=chosen.name,
            ms=(time.perf_counter() - started) * 1000.0,
            claims=claims,
            model=None if model is None else str(model),
            revision=None if revision is None else str(revision),
            language=answer_lang,
            context_languages=context_langs,
            error=error,
            window_version=cast("int | None", identity.get("window_version")),
        )

    try:
        claims = [] if not chunks or not text else build_claims(text, chunks)
        if not claims:
            return VerifyResult(stage=stage(0), verdicts=(), call=None, identity=identity)
        if unsupported:
            return VerifyResult(
                stage=stage(len(claims), UNSUPPORTED_LANGUAGE),
                verdicts=None,
                call=None,
                identity=identity,
                error=UNSUPPORTED_LANGUAGE,
            )
        async with asyncio.timeout(timeout_s):
            outcome = await chosen.verify(claims, {c.chunk_id: c.text for c in chunks})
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
        stage=stage(len(claims), outcome.error),
        verdicts=outcome.verdicts,
        call=outcome.call,
        identity=identity,
        error=outcome.error,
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
