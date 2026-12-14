"""Pick the verifier (ANS-4): the default follows the embedder, so fake without the model extra."""

import logging
from typing import Literal

from evidencerag.adapters.embedders.factory import e5_available
from evidencerag.adapters.verifiers.entailment import FakeEntailment, LlmEntailment, NliEntailment
from evidencerag.adapters.verifiers.verifier import EntailmentVerifier
from evidencerag.core.llm import LLMClient
from evidencerag.core.verification import Thresholds
from evidencerag.domain.verification import Verifier
from evidencerag.model_pins import NLI_MODEL_ID, NLI_REVISION

logger = logging.getLogger(__name__)
VerifierKind = Literal["nli", "llm", "fake"]


def resolve_kind(requested: VerifierKind | None, embedder: str) -> VerifierKind:
    if requested is not None:
        return requested
    return "nli" if embedder == "e5" and e5_available() else "fake"


def make_verifier(
    requested: VerifierKind | None,
    *,
    embedder: str,
    llm: LLMClient,
    llm_model: str,
    thresholds: Thresholds,
) -> Verifier:
    kind = resolve_kind(requested, embedder)
    logger.info("claim verifier: %s", kind)
    if kind == "nli":
        return EntailmentVerifier(
            NliEntailment(),
            name="nli",
            thresholds=thresholds,
            model=NLI_MODEL_ID,
            revision=NLI_REVISION,
        )
    if kind == "llm":
        return EntailmentVerifier(
            LlmEntailment(llm, llm_model), name="llm", thresholds=thresholds, model=llm_model
        )
    return EntailmentVerifier(FakeEntailment(), name="fake", thresholds=thresholds)
