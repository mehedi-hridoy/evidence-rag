"""Embedder port (PRD §5). Pure: no I/O, implementations live in adapters."""

from collections.abc import Mapping, Sequence
from typing import Literal, Protocol

import numpy as np
import numpy.typing as npt

Vector = npt.NDArray[np.float32]
EmbedKind = Literal["query", "passage"]


class InvalidTextError(ValueError):
    """Text that cannot be encoded as UTF-8 (e.g. a lone surrogate)."""


class EmbeddingServiceError(RuntimeError):
    """A hosted embedder failed after its retries. The message never holds the response body: it
    could echo the key."""


class Embedder(Protocol):
    """Turns text into L2-normalised float32 vectors of ``dim`` dimensions.

    Prefixing is the embedder's job (ADR-0026); callers pass raw text. Identity members
    are read-only so wrappers can satisfy the protocol with properties.
    """

    @property
    def model_id(self) -> str: ...

    @property
    def revision(self) -> str: ...

    @property
    def dim(self) -> int: ...

    @property
    def max_seq_length(self) -> int: ...

    @property
    def prefixes(self) -> Mapping[EmbedKind, str]: ...

    def model_input(self, kind: EmbedKind, text: str) -> str:
        """The exact string the model sees (prefix included); the cache hashes this."""
        ...

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        """Embed raw texts, one vector per text, in order."""
        ...
