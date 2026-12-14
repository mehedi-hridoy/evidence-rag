"""Cross-encoder reranker (RET-4, ADR-0038). Heavy imports are lazy so tests never load torch."""

import threading
from collections.abc import Sequence
from typing import Any

import anyio.to_thread

from evidencerag.domain.pipeline import RERANKER_MODEL
from evidencerag.domain.retrieval import ContextChunk, Hit

MODEL_ID = RERANKER_MODEL
REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"  # ADR-0038; scores are raw logits


class CrossEncoderReranker:
    def __init__(self, model_id: str = MODEL_ID, model: Any = None) -> None:
        """``model`` injects a CrossEncoder-like object (tests); None loads the real one."""
        self.model_id = model_id
        self._model: Any = model
        self._lock = threading.Lock()

    async def rerank(self, query: str, chunks: Sequence[ContextChunk], top_n: int) -> list[Hit]:
        if not chunks or top_n < 1:
            return []
        return await anyio.to_thread.run_sync(self._rerank_sync, query, list(chunks), top_n)

    def _load(self) -> Any:
        if self._model is None:
            from evidencerag.adapters.embedders.e5 import _configure_torch

            _configure_torch()
            import torch
            from sentence_transformers import CrossEncoder

            # Identity: raw logits whatever the model config says (ADR-0038 §1/§5).
            self._model = CrossEncoder(
                self.model_id,
                revision=REVISION,
                device="cpu",
                activation_fn=torch.nn.Identity(),
            )
        return self._model

    def _rerank_sync(self, query: str, chunks: list[ContextChunk], top_n: int) -> list[Hit]:
        with self._lock:  # one inference at a time (determinism)
            model = self._load()
            scores = [
                float(s)
                for s in model.predict(
                    [(query, c.text) for c in chunks],
                    batch_size=1,  # no cross-pair padding: scores independent of the candidate set
                )
            ]
        order = sorted(range(len(chunks)), key=lambda i: (-scores[i], i))[:top_n]
        return [
            Hit(chunk_id=chunks[i].chunk_id, rank=r, score=scores[i])
            for r, i in enumerate(order, start=1)
        ]
