"""Entailment scorers ``(premise, hypothesis) -> P(entailed)`` (ANS-4, ADR-008).

They are synchronous and called from a worker thread (see ``EntailmentVerifier``). Heavy imports
are lazy so tests never load torch.
"""

import re
import threading
from typing import Any

from evidencerag.model_pins import NLI_MODEL_ID, NLI_REVISION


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
