"""multilingual-e5-small adapter (ADR-0026). Heavy imports are lazy so tests never load torch."""

import contextlib
import threading
from collections.abc import Mapping, Sequence
from typing import Any

import anyio.to_thread
import numpy as np

from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.model_pins import E5_MODEL_ID, E5_REVISION

MODEL_ID = E5_MODEL_ID
REVISION = E5_REVISION
DIM = 384
MAX_TOKENS = 512
PREFIXES: Mapping[EmbedKind, str] = {"query": "query: ", "passage": "passage: "}

_torch_lock = threading.Lock()
_torch_configured = False


def _configure_torch() -> None:
    """Once per process, before any torch work (interop setting raises if called later)."""
    global _torch_configured
    with _torch_lock:
        if _torch_configured:
            return
        import torch

        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)
        torch.use_deterministic_algorithms(True)
        _torch_configured = True


class InputTooLongError(ValueError):
    pass


class E5Embedder:
    model_id = MODEL_ID
    revision = REVISION
    dim = DIM
    max_seq_length = MAX_TOKENS
    prefixes = PREFIXES

    def __init__(self, model: Any = None) -> None:
        """``model`` injects a SentenceTransformer-like object (tests); None loads the real one."""
        self._model: Any = model
        self._injected = model is not None
        self._lock = threading.Lock()

    def model_input(self, kind: EmbedKind, text: str) -> str:
        return PREFIXES[kind] + text

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        inputs = [self.model_input(kind, t) for t in texts]
        # Off the event loop; the lock keeps one inference at a time (determinism).
        return await anyio.to_thread.run_sync(self._embed_sync, inputs)

    def _load(self) -> Any:
        if self._model is None:
            _configure_torch()
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(MODEL_ID, revision=REVISION, device="cpu")
            self._model.eval()
        return self._model

    def _inference_ctx(self) -> Any:
        if self._injected:
            return contextlib.nullcontext()
        import torch

        return torch.inference_mode()

    def _embed_sync(self, inputs: list[str]) -> list[Vector]:
        with self._lock:
            model = self._load()
            out: list[Vector] = []
            for text in inputs:  # batch size 1: no padding
                n_tokens = len(model.tokenizer(text)["input_ids"])  # special tokens included
                if n_tokens > MAX_TOKENS:
                    raise InputTooLongError(f"{n_tokens} tokens exceeds {MAX_TOKENS}")
                with self._inference_ctx():
                    vec = model.encode([text], normalize_embeddings=False, batch_size=1)[0]
                arr = np.asarray(vec, dtype=np.float32)
                if arr.shape != (DIM,) or abs(float(np.linalg.norm(arr)) - 1.0) >= 1e-5:
                    raise ValueError("embedding is not a 384-dim unit vector")
                out.append(arr)
            return out
