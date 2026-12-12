"""Deterministic fake embedder (ADR-0026 point 8). Counts calls so tests can assert on them."""

import hashlib
from collections.abc import Mapping, Sequence

import numpy as np

from evidencerag.core.embedding import EmbedKind, Vector

PREFIXES: Mapping[EmbedKind, str] = {"query": "query: ", "passage": "passage: "}


class FakeEmbedder:
    model_id = "fake-embedder"
    revision = "0"
    dim = 384
    max_seq_length = 512
    prefixes = PREFIXES

    def __init__(self) -> None:
        self.calls = 0  # embed() invocations
        self.texts_embedded = 0  # individual texts that reached the "model"

    def model_input(self, kind: EmbedKind, text: str) -> str:
        return PREFIXES[kind] + text

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        self.calls += 1
        self.texts_embedded += len(texts)
        return [self._one(self.model_input(kind, t)) for t in texts]

    def _one(self, model_input: str) -> Vector:
        seed = int(hashlib.sha256(model_input.encode("utf-8")).hexdigest()[:16], 16)
        v = np.random.default_rng(seed).standard_normal(self.dim).astype(np.float32)
        return (v / np.linalg.norm(v)).astype(np.float32)


class FakeTokenizer:
    """Whitespace-token spans; the tokenizer paired with FakeEmbedder."""

    def token_spans(self, text: str) -> list[tuple[int, int]]:
        spans: list[tuple[int, int]] = []
        i = 0
        for word in text.split():
            start = text.index(word, i)
            spans.append((start, start + len(word)))
            i = start + len(word)
        return spans
