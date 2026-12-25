"""Gemini embeddings over HTTP (ADR-0067), for servers too small to hold e5."""

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence

import httpx
import numpy as np

from evidencerag.core.embedding import EmbeddingServiceError, EmbedKind, Vector

URL = "https://generativelanguage.googleapis.com/v1beta/openai/embeddings"
MODEL_ID = "gemini-embedding-2"
DIM = 384  # the width of the vector column; the service shortens and normalises
# Documented for this model: https://aistudio.google.com/docs/embeddings
PREFIXES: Mapping[EmbedKind, str] = {
    "query": "task: search result | query: ",
    "passage": "title: none | text: ",
}
# A person waits for a query; a document can wait for the next minute's allowance.
RETRY_DELAYS_S: Mapping[EmbedKind, tuple[float, ...]] = {
    "query": (0.5, 1.5),
    "passage": (2.0, 10.0, 30.0, 60.0),
}
# For one try, connecting included. A query took about 0.6 s; it fails after 14 s at worst.
TRY_TIMEOUT_S: Mapping[EmbedKind, float] = {"query": 4.0, "passage": 30.0}
# Vectors shortened by the service are unit length only to about 1e-3.
NORM_TOLERANCE = 1e-2


class GeminiEmbedder:
    model_id = MODEL_ID
    revision = f"dim{DIM}"  # the service publishes no revision
    dim = DIM
    max_seq_length = 8192
    prefixes = PREFIXES

    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        try_timeout_s: float | None = None,
    ) -> None:
        self._key = api_key
        self._transport = transport
        self._sleep = sleep
        self._try_timeout_s = try_timeout_s  # tests

    def model_input(self, kind: EmbedKind, text: str) -> str:
        return PREFIXES[kind] + text

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        body = {
            "model": MODEL_ID,
            "input": [self.model_input(kind, t) for t in texts],
            "dimensions": DIM,
        }
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {self._key}"},
            timeout=None,  # one limit for the whole try, below
            transport=self._transport,
        ) as http:
            for delay in (*RETRY_DELAYS_S[kind], None):
                try:
                    async with asyncio.timeout(self._try_timeout_s or TRY_TIMEOUT_S[kind]):
                        response = await http.post(URL, json=body)
                    status = response.status_code
                except TimeoutError:
                    failure = "did not answer in time"
                except httpx.HTTPError as exc:
                    failure = f"connection failed: {type(exc).__name__}"
                else:
                    if status == 200:
                        return _vectors(response, len(texts))
                    failure = f"returned {status}"
                    if status != 429 and status < 500:
                        break
                if delay is not None:
                    await self._sleep(delay)
        raise EmbeddingServiceError(f"the embedding service {failure}")


def _vectors(response: httpx.Response, expected: int) -> list[Vector]:
    try:
        items = sorted(response.json()["data"], key=lambda item: item.get("index", 0))
        vectors = [np.asarray(item["embedding"], dtype=np.float32) for item in items]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise EmbeddingServiceError("the embedding service sent a malformed reply") from exc
    if len(vectors) != expected:
        raise EmbeddingServiceError("the embedding service sent the wrong number of vectors")
    out: list[Vector] = []
    for vector in vectors:
        norm = float(np.linalg.norm(vector))
        if vector.shape != (DIM,) or not abs(norm - 1.0) < NORM_TOLERANCE:
            raise EmbeddingServiceError(f"an embedding is not a {DIM}-dim unit vector")
        out.append((vector / norm).astype(np.float32))
    return out


# At most 4 letters or digits to a piece. Bangla vowel signs are not "word" characters to ``re``,
# so that block is named.
_PIECE = re.compile(r"(?:[^\W_]|[\u0980-\u09ff]){1,4}|\S")


class PieceTokenizer:
    """Approximate token spans without a model file, only to size chunks. A chunk is at most 500
    pieces and the service takes 8,192 tokens, so an approximation cannot overflow it."""

    def token_spans(self, text: str) -> list[tuple[int, int]]:
        return [m.span() for m in _PIECE.finditer(text)]
