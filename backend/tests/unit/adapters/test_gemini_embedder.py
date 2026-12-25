"""Gemini embeddings (ADR-0067), against a fake transport."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx
import numpy as np
import pytest

from evidencerag.adapters.embedders.factory import make_embedder_pair
from evidencerag.adapters.embedders.gemini import (
    DIM,
    RETRY_DELAYS_S,
    TRY_TIMEOUT_S,
    GeminiEmbedder,
    PieceTokenizer,
)
from evidencerag.core.embedding import EmbeddingServiceError, EmbedKind


def _unit(position: int, length: float = 1.0) -> list[float]:
    return [length if i == position else 0.0 for i in range(DIM)]


def _reply(*vectors: list[float]) -> httpx.Response:
    data = [{"index": i, "embedding": v} for i, v in enumerate(vectors)]
    return httpx.Response(200, json={"data": data[::-1]})  # out of order on purpose


def _embed(
    handler: Callable[[httpx.Request], httpx.Response],
    kind: EmbedKind = "query",
    texts: tuple[str, ...] = ("a",),
) -> tuple[Any, list[float]]:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    embedder = GeminiEmbedder("secret", transport=httpx.MockTransport(handler), sleep=sleep)
    return asyncio.run(embedder.embed(kind, texts)), waits


def test_sends_prefixed_texts_and_keeps_their_order() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer secret"
        sent.append(json.loads(request.content))
        return _reply(_unit(0), _unit(1, 1.004))

    vectors, _ = _embed(handler, "passage", ("a", "b"))
    assert sent[0]["input"] == ["title: none | text: a", "title: none | text: b"]
    assert sent[0]["dimensions"] == DIM
    assert [int(np.argmax(v)) for v in vectors] == [0, 1]
    assert all(abs(float(np.linalg.norm(v)) - 1.0) < 1e-6 for v in vectors)


@pytest.mark.parametrize(("kind", "tries"), [("query", 3), ("passage", 5)])
def test_waits_and_tries_again_when_the_service_is_full(kind: EmbedKind, tries: int) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, text="secret")

    with pytest.raises(EmbeddingServiceError, match="returned 429") as failed:
        _embed(handler, kind)
    assert len(calls) == tries
    assert "secret" not in str(failed.value)


def test_recovers_after_a_broken_connection() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("down")
        return _reply(_unit(0))

    vectors, waits = _embed(handler)
    assert (len(vectors), waits) == (1, [0.5])


def test_a_service_that_hangs_is_given_up_on() -> None:
    calls: list[int] = []

    async def hang(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        await asyncio.Event().wait()
        raise AssertionError

    async def no_wait(seconds: float) -> None: ...

    embedder = GeminiEmbedder(
        "k", transport=httpx.MockTransport(hang), sleep=no_wait, try_timeout_s=0.01
    )
    with pytest.raises(EmbeddingServiceError, match="in time"):
        asyncio.run(embedder.embed("query", ["a"]))
    assert len(calls) == 3
    assert 3 * TRY_TIMEOUT_S["query"] + sum(RETRY_DELAYS_S["query"]) <= 14  # as ADR-0067 says


def test_a_refused_key_is_not_tried_again() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(403)

    with pytest.raises(EmbeddingServiceError, match="403"):
        _embed(handler)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "reply",
    [
        _reply(_unit(0), _unit(1)),
        _reply([1.0]),
        _reply(_unit(0, 0.5)),
        httpx.Response(200, text=json.dumps({"data": [{"embedding": [float("nan")] * DIM}]})),
        httpx.Response(200, json={"data": None}),
        httpx.Response(200, text="<html>"),
    ],
)
def test_a_bad_reply_is_refused(reply: httpx.Response) -> None:
    with pytest.raises(EmbeddingServiceError):
        _embed(lambda _: reply)


def test_pieces_keep_bangla_vowel_signs_with_their_letters() -> None:
    text = "Rent: 18,500 বাসা ভাড়া"
    pieces = [text[a:b] for a, b in PieceTokenizer().token_spans(text)]
    assert pieces == ["Rent", ":", "18", ",", "500", "বাসা", "ভাড়া"[:4], "ভাড়া"[4:]]


def test_needs_a_key() -> None:
    with pytest.raises(RuntimeError, match="EVIDENCERAG_EMBEDDER_API_KEY"):
        make_embedder_pair("gemini")
    assert make_embedder_pair("gemini", api_key="k")[0].dim == DIM
