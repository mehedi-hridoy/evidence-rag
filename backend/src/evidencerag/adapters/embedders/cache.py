"""Embedding cache keyed by (model, revision, text hash); ADR-0026 point 7."""

import hashlib
from collections.abc import Mapping, Sequence
from typing import Protocol

from evidencerag.core.embedding import Embedder, EmbedKind, InvalidTextError, Vector


def text_hash(model_input: str) -> str:
    """sha256 hex of the UTF-8 model input, prefix included.

    Raises InvalidTextError for text that is not valid Unicode (lone surrogates).
    """
    try:
        data = model_input.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise InvalidTextError("text is not valid Unicode (lone surrogate)") from exc
    return hashlib.sha256(data).hexdigest()


def _frozen(v: Vector) -> Vector:
    out = v.copy()
    out.flags.writeable = False
    return out


class EmbeddingCache(Protocol):
    async def get_many(
        self, model: str, revision: str, hashes: Sequence[str]
    ) -> dict[str, Vector]: ...

    async def put_many(self, model: str, revision: str, items: Mapping[str, Vector]) -> None: ...


class InMemoryEmbeddingCache:
    """Stores and returns read-only arrays, so callers cannot poison the cache."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str, str], Vector] = {}

    async def get_many(self, model: str, revision: str, hashes: Sequence[str]) -> dict[str, Vector]:
        return {
            h: self._data[(model, revision, h)]
            for h in hashes
            if (model, revision, h) in self._data
        }

    async def put_many(self, model: str, revision: str, items: Mapping[str, Vector]) -> None:
        for h, v in items.items():
            self._data[(model, revision, h)] = _frozen(v)


class CachedEmbedder:
    """Wraps an Embedder; only cache misses reach the model, each distinct input once.

    Returned vectors are fresh writable copies, so duplicates never share an array.
    """

    def __init__(self, inner: Embedder, cache: EmbeddingCache) -> None:
        self._inner = inner
        self._cache = cache

    @property
    def cache(self) -> EmbeddingCache:
        return self._cache

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def revision(self) -> str:
        return self._inner.revision

    @property
    def dim(self) -> int:
        return self._inner.dim

    @property
    def max_seq_length(self) -> int:
        return self._inner.max_seq_length

    @property
    def prefixes(self) -> Mapping[EmbedKind, str]:
        return self._inner.prefixes

    def model_input(self, kind: EmbedKind, text: str) -> str:
        return self._inner.model_input(kind, text)

    def passage_text_hash(self, text: str) -> str:
        """Cache key (and chunks.text_hash) for a passage: sha256 of the prefixed input."""
        return text_hash(self.model_input("passage", text))

    async def embed_passages(self, texts: Sequence[str]) -> list[Vector]:
        return await self.embed("passage", texts)

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        hashes = [text_hash(self.model_input(kind, t)) for t in texts]
        found = await self._cache.get_many(self.model_id, self.revision, list(set(hashes)))
        missing: dict[str, str] = {}
        for h, t in zip(hashes, texts, strict=True):
            if h not in found and h not in missing:
                missing[h] = t
        if missing:
            vectors = await self._inner.embed(kind, list(missing.values()))
            fresh = dict(zip(missing, vectors, strict=True))
            await self._cache.put_many(self.model_id, self.revision, fresh)
            found.update(fresh)
        return [found[h].copy() for h in hashes]
