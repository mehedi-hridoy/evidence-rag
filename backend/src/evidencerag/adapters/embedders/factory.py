"""Pick the embedder and tokenizer pair (ADR-0026): e5 when the `model` extra is installed."""

import importlib.util
import logging
from typing import Literal

from evidencerag.adapters.embedders.fake import FakeEmbedder, FakeTokenizer
from evidencerag.core.embedding import Embedder
from evidencerag.domain.index_build import Tokenizer

logger = logging.getLogger(__name__)
EmbedderKind = Literal["e5", "fake"]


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


def make_embedder_pair(requested: EmbedderKind) -> tuple[Embedder, Tokenizer]:
    kind = resolve_kind(requested)
    logger.info("index-build embedder: %s", kind)
    if kind == "fake":
        return FakeEmbedder(), FakeTokenizer()
    from evidencerag.adapters.embedders.e5 import E5Embedder
    from evidencerag.adapters.embedders.e5_tokenizer import E5Tokenizer

    return E5Embedder(), E5Tokenizer()
