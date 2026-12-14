"""Entailment scorers ``(premise, hypothesis) -> P(entailed)`` (ANS-4, ADR-008).

They are synchronous and called from a worker thread (see ``EntailmentVerifier``). Heavy imports
are lazy so tests never load torch.
"""

import logging
import re
import threading
from typing import Any

import anyio.from_thread

from evidencerag.core.llm import LLMClient, Message

logger = logging.getLogger(__name__)

NLI_MODEL_ID = "cross-encoder/nli-deberta-v3-xsmall"  # pinned by ADR-0038
NLI_REVISION = "a150876415327c80daeff35ca6f68f5ed8cf5c24"


class NliEntailment:
    """Local NLI cross-encoder; entailment probability from the softmaxed logits."""

    name = "nli"

    def __init__(self, model: Any = None) -> None:
        """``model`` injects a CrossEncoder-like object (tests); None loads the real one lazily."""
        self._model: Any = model
        self._lock = threading.Lock()
        self._entail_idx = 1

    def _load(self) -> Any:
        """Load the model. The caller must hold ``self._lock``."""
        if self._model is None:
            from evidencerag.adapters.embedders.e5 import _configure_torch

            _configure_torch()
            import torch
            from sentence_transformers import CrossEncoder

            # Identity: predict(apply_softmax=True) must see raw logits, whatever the model
            # config names as its activation (ADR-0038; same as the reranker).
            model = CrossEncoder(
                NLI_MODEL_ID,
                revision=NLI_REVISION,
                device="cpu",
                activation_fn=torch.nn.Identity(),
            )
            id2label = getattr(getattr(model, "config", None), "id2label", None) or {}
            labels = {str(label).lower(): int(idx) for idx, label in id2label.items()}
            expected = {"entailment", "contradiction", "neutral"}
            if not expected <= labels.keys():
                raise RuntimeError(
                    f"{NLI_MODEL_ID}@{NLI_REVISION}: id2label {id2label!r} does not contain "
                    f"the expected labels {sorted(expected)}"
                )
            self._entail_idx = labels["entailment"]
            self._model = model
        return self._model

    def __call__(self, premise: str, hypothesis: str) -> float:
        # One inference at a time: HF fast tokenizers are not thread-safe ("Already borrowed").
        with self._lock:
            model = self._load()
            probs = model.predict([(premise, hypothesis)], apply_softmax=True, batch_size=1)
            return float(probs[0][self._entail_idx])


_RUBRIC = (
    "You check whether a claim is supported by a passage. Answer with exactly one word: "
    "yes if the passage states or directly implies the whole claim, otherwise no. "
    "Do not explain."
)


def parse_yes_no(text: str) -> bool | None:
    """Strict: the whole reply must be yes or no (case, surrounding space and a final period
    ignored). Anything else is None."""
    word = text.strip().lower().rstrip(".").strip()
    if word == "yes":
        return True
    if word == "no":
        return False
    return None


class LlmEntailment:
    """LLM judge: temperature 0, fixed rubric, yes/no. Unparseable replies count as not entailed.

    ``__call__`` must run in a worker thread started by ``anyio.to_thread``.
    """

    name = "llm"

    def __init__(self, llm: LLMClient, model: str) -> None:
        self._llm = llm
        self._model = model

    @staticmethod
    def messages(premise: str, hypothesis: str) -> list[Message]:
        return [
            Message("system", _RUBRIC),
            Message("user", f"Passage:\n{premise}\n\nClaim:\n{hypothesis}\n\nAnswer (yes or no):"),
        ]

    async def ask(self, premise: str, hypothesis: str) -> float:
        done = await self._llm.complete(
            self.messages(premise, hypothesis), self._model, temperature=0.0, max_tokens=5
        )
        verdict = parse_yes_no(done.text)
        if verdict is None:
            logger.warning("unparseable verifier reply; treated as not entailed")
        return 1.0 if verdict else 0.0

    def __call__(self, premise: str, hypothesis: str) -> float:
        return anyio.from_thread.run(self.ask, premise, hypothesis)


_TOKEN_RE = re.compile(r"\w+")
_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "were",
        "be",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "and",
        "or",
        "it",
        "its",
        "this",
        "that",
        "with",
        "as",
        "by",
    ]
)


class FakeEntailment:
    """Deterministic: share of the claim's content tokens that appear in the passage."""

    name = "fake"

    def __call__(self, premise: str, hypothesis: str) -> float:
        claim = {t for t in _TOKEN_RE.findall(hypothesis.lower()) if t not in _STOP}
        if not claim:
            return 0.0
        passage = set(_TOKEN_RE.findall(premise.lower()))
        return len(claim & passage) / len(claim)
