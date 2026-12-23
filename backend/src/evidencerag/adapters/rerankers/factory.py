"""Pick the reranker, like the embedder: the real model needs the `model` extra."""

from typing import Literal

from evidencerag.adapters.embedders.factory import e5_available
from evidencerag.adapters.rerankers.fake import FakeReranker
from evidencerag.domain.retrieval import Reranker

RerankerKind = Literal["cross_encoder", "fake"]


def make_reranker(requested: RerankerKind) -> Reranker:
    if requested == "fake":
        return FakeReranker()
    if not e5_available():
        raise RuntimeError(
            "EVIDENCERAG_RERANKER=cross_encoder needs the `model` extra (uv sync --extra model); "
            "set EVIDENCERAG_RERANKER=fake for tests"
        )
    from evidencerag.adapters.rerankers.cross_encoder import CrossEncoderReranker

    return CrossEncoderReranker()
