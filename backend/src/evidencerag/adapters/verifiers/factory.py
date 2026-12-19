"""Build the claim verifier (ANS-4, ADR-0040 §2): from a ``verify`` block, or from chat's env."""

import logging
from typing import Literal

from evidencerag.adapters.embedders.factory import e5_available
from evidencerag.adapters.verifiers.entailment import FakeEntailment, NliEntailment
from evidencerag.adapters.verifiers.llm_verifier import LlmVerifier
from evidencerag.adapters.verifiers.verifier import EntailmentVerifier
from evidencerag.core.llm import LLMClient
from evidencerag.core.verification import DEFAULT_THRESHOLDS, Thresholds
from evidencerag.domain.pipeline import VerifyConfig
from evidencerag.domain.verification import Verifier
from evidencerag.model_pins import NLI_MODEL_ID, NLI_REVISION

logger = logging.getLogger(__name__)
VerifierKind = Literal["nli", "llm", "fake"]


def resolve_kind(requested: VerifierKind | None, embedder: str) -> VerifierKind:
    if requested is not None:
        return requested
    return "nli" if embedder == "e5" and e5_available() else "fake"


def make_verifier(cfg: VerifyConfig, *, llm: LLMClient, default_model: str) -> Verifier:
    """``llm`` should be a ``CachedLLMClient``; ``default_model`` is used when ``cfg.model`` is
    None. Unset thresholds fall back to the defaults."""
    thresholds = Thresholds(
        supported=(
            DEFAULT_THRESHOLDS.supported
            if cfg.supported_threshold is None
            else cfg.supported_threshold
        ),
        misattributed=(
            DEFAULT_THRESHOLDS.misattributed
            if cfg.misattributed_threshold is None
            else cfg.misattributed_threshold
        ),
    )
    if cfg.kind == "nli":
        return EntailmentVerifier(
            NliEntailment(),
            name="nli",
            thresholds=thresholds,
            model=NLI_MODEL_ID,
            revision=NLI_REVISION,
        )
    if cfg.kind == "llm":
        return LlmVerifier(llm, cfg.model or default_model)
    return EntailmentVerifier(FakeEntailment(), name="fake", thresholds=thresholds)


def make_chat_verifier(
    requested: VerifierKind | None,
    *,
    embedder: str,
    llm: LLMClient,
    llm_model: str,
    thresholds: Thresholds,
) -> Verifier:
    """The env-built chat verifier: kind from settings (default follows the embedder), env
    thresholds for nli/fake."""
    kind = resolve_kind(requested, embedder)
    logger.info("claim verifier: %s", kind)
    cfg = (
        VerifyConfig(kind="llm")
        if kind == "llm"
        else VerifyConfig(
            kind=kind,
            supported_threshold=thresholds.supported,
            misattributed_threshold=thresholds.misattributed,
        )
    )
    return make_verifier(cfg, llm=llm, default_model=llm_model)
