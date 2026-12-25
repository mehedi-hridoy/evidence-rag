"""Pick the embedder and tokenizer pair: e5 (ADR-0026, needs the `model` extra), the Gemini
service (ADR-0067, needs a key) or the fake."""

import importlib.util
import logging
from typing import Literal

from evidencerag.adapters.embedders.fake import FakeEmbedder, FakeTokenizer
from evidencerag.core.embedding import Embedder
from evidencerag.domain.index_build import Tokenizer

logger = logging.getLogger(__name__)
EmbedderKind = Literal["e5", "gemini", "fake"]


def e5_available() -> bool:
    return all(
        importlib.util.find_spec(m) is not None for m in ("sentence_transformers", "transformers")
    )


def resolve_kind(requested: EmbedderKind) -> EmbedderKind:
    if requested == "e5" and not e5_available():
        raise RuntimeError(
            "EVIDENCERAG_EMBEDDER=e5 needs the `model` extra (uv sync --extra model); "
            "set EVIDENCERAG_EMBEDDER=fake for tests"
        )
    return requested


def make_embedder_pair(requested: EmbedderKind, *, api_key: str = "") -> tuple[Embedder, Tokenizer]:
    kind = resolve_kind(requested)
    logger.info("index-build embedder: %s", kind)
    if kind == "fake":
        return FakeEmbedder(), FakeTokenizer()
    if kind == "gemini":
        if not api_key:
            raise RuntimeError("EVIDENCERAG_EMBEDDER=gemini needs EVIDENCERAG_EMBEDDER_API_KEY")
        from evidencerag.adapters.embedders.gemini import GeminiEmbedder, PieceTokenizer

        return GeminiEmbedder(api_key), PieceTokenizer()
    from evidencerag.adapters.embedders.e5 import E5Embedder
    from evidencerag.adapters.embedders.e5_tokenizer import E5Tokenizer

    return E5Embedder(), E5Tokenizer()
