import asyncio
import hashlib
import subprocess
import sys
import threading
from collections.abc import Coroutine
from typing import Any

import numpy as np
import pytest

from evidencerag.adapters.embedders.cache import CachedEmbedder, InMemoryEmbeddingCache, text_hash
from evidencerag.adapters.embedders.e5 import MODEL_ID, REVISION, E5Embedder
from evidencerag.adapters.embedders.environment import library_versions
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.embedding import Embedder, InvalidTextError


def run(coro: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coro)


def test_fake_is_deterministic_unit_384() -> None:
    a = run(FakeEmbedder().embed("passage", ["hello"]))[0]
    b = run(FakeEmbedder().embed("passage", ["hello"]))[0]
    assert a.dtype == np.float32 and a.shape == (384,)
    assert a.tobytes() == b.tobytes()
    assert abs(float(np.linalg.norm(a)) - 1.0) < 1e-5


def test_query_and_passage_differ() -> None:
    f = FakeEmbedder()
    q, p = run(f.embed("query", ["x"]))[0], run(f.embed("passage", ["x"]))[0]
    assert q.tobytes() != p.tobytes()


def test_text_hash_includes_prefix() -> None:
    f = FakeEmbedder()
    assert text_hash(f.model_input("query", "x")) == hashlib.sha256(b"query: x").hexdigest()


def test_second_call_makes_no_model_call() -> None:
    fake = FakeEmbedder()
    cached = CachedEmbedder(fake, InMemoryEmbeddingCache())
    first = run(cached.embed("passage", ["a", "b", "a"]))
    assert fake.calls == 1 and fake.texts_embedded == 2  # duplicates embedded once
    second = run(cached.embed("passage", ["a", "b", "a"]))
    assert fake.calls == 1
    assert [v.tobytes() for v in first] == [v.tobytes() for v in second]


def test_partial_hit_embeds_only_misses_in_order() -> None:
    fake = FakeEmbedder()
    cached = CachedEmbedder(fake, InMemoryEmbeddingCache())
    run(cached.embed("passage", ["a"]))
    out = run(cached.embed("passage", ["b", "a"]))
    assert fake.texts_embedded == 2
    assert out[0].tobytes() == run(FakeEmbedder().embed("passage", ["b"]))[0].tobytes()


def test_cache_keyed_by_revision() -> None:
    cache = InMemoryEmbeddingCache()
    fake = FakeEmbedder()
    run(CachedEmbedder(fake, cache).embed("passage", ["a"]))
    fake.revision = "1"
    run(CachedEmbedder(fake, cache).embed("passage", ["a"]))
    assert fake.calls == 2


def test_e5_pins_and_prefixes() -> None:
    e = E5Embedder()
    assert (e.model_id, e.revision) == (MODEL_ID, REVISION)
    assert e.model_input("query", "q") == "query: q"
    assert e.model_input("passage", "p") == "passage: p"


@pytest.mark.model
def test_e5_real_model_is_byte_identical_across_calls() -> None:
    e = E5Embedder()
    a = run(e.embed("passage", ["hello world"]))[0]
    b = run(e.embed("passage", ["hello world"]))[0]
    assert a.tobytes() == b.tobytes()


# --- QA break-it additions (#40) ---


def test_empty_input_returns_empty_without_model_call() -> None:
    fake = FakeEmbedder()
    assert run(CachedEmbedder(fake, InMemoryEmbeddingCache()).embed("passage", [])) == []
    assert fake.calls == 0


def test_same_text_query_then_passage_is_two_model_calls() -> None:
    fake = FakeEmbedder()
    cached = CachedEmbedder(fake, InMemoryEmbeddingCache())
    q = run(cached.embed("query", ["x"]))[0]
    p = run(cached.embed("passage", ["x"]))[0]
    assert fake.texts_embedded == 2
    assert q.tobytes() != p.tobytes()


def test_hit_in_the_middle_keeps_order() -> None:
    fake = FakeEmbedder()
    cached = CachedEmbedder(fake, InMemoryEmbeddingCache())
    run(cached.embed("passage", ["b"]))
    out = run(cached.embed("passage", ["a", "b", "c"]))
    expected = run(FakeEmbedder().embed("passage", ["a", "b", "c"]))
    assert [v.tobytes() for v in out] == [v.tobytes() for v in expected]
    assert fake.texts_embedded == 3  # b once, a and c once each


def test_mutating_a_returned_vector_does_not_poison_the_cache() -> None:
    cached = CachedEmbedder(FakeEmbedder(), InMemoryEmbeddingCache())
    first = run(cached.embed("passage", ["a"]))[0]
    pristine = first.copy()
    first[:] = 0.0
    assert run(cached.embed("passage", ["a"]))[0].tobytes() == pristine.tobytes()


def test_duplicate_inputs_do_not_share_one_array() -> None:
    out = run(CachedEmbedder(FakeEmbedder(), InMemoryEmbeddingCache()).embed("passage", ["a", "a"]))
    assert out[0] is not out[1]


def test_lone_surrogate_text_raises_typed_error() -> None:
    cached = CachedEmbedder(FakeEmbedder(), InMemoryEmbeddingCache())
    with pytest.raises(InvalidTextError):
        run(cached.embed("passage", ["bad \ud800 text"]))


def test_e5_empty_batch_does_not_load_model() -> None:
    e = E5Embedder()
    assert run(e.embed("passage", [])) == []
    assert e._model is None


def test_cached_embedder_satisfies_embedder_protocol() -> None:
    cached: Embedder = CachedEmbedder(FakeEmbedder(), InMemoryEmbeddingCache())
    assert (cached.dim, cached.max_seq_length) == (384, 512)
    assert cached.prefixes["passage"] == "passage: "


def test_passage_text_hash_and_embed_passages() -> None:
    cached = CachedEmbedder(FakeEmbedder(), InMemoryEmbeddingCache())
    assert cached.passage_text_hash("x") == hashlib.sha256(b"passage: x").hexdigest()
    assert run(cached.embed_passages(["x"]))[0].shape == (384,)


def test_library_versions_reports_numpy() -> None:
    assert library_versions()["numpy"] == np.__version__


class _StubModel:
    """SentenceTransformer-like stub; encode() blocks until released by the test."""

    def __init__(self, gate: threading.Event | None = None) -> None:
        self.gate = gate
        self.thread: int | None = None
        self.encoded = 0

    def tokenizer(self, text: str) -> dict[str, list[int]]:
        return {"input_ids": [0] * (len(text.split()) + 2)}

    def encode(self, texts: list[str], **kw: Any) -> np.ndarray:
        self.encoded += 1
        self.thread = threading.get_ident()
        if self.gate is not None:
            assert self.gate.wait(timeout=5), "event loop never ran: inference blocked it"
        assert kw["normalize_embeddings"] is False and kw["batch_size"] == 1
        v = np.zeros((1, 384), dtype=np.float32)
        v[0, 0] = 1.0
        return v


def test_e5_stub_model_empty_batch_never_touches_model() -> None:
    stub = _StubModel()
    assert run(E5Embedder(model=stub).embed("passage", [])) == []
    assert stub.encoded == 0


def test_e5_inference_runs_off_the_event_loop() -> None:
    gate = threading.Event()
    stub = _StubModel(gate)
    e5 = E5Embedder(model=stub)

    async def scenario() -> Any:
        loop_thread = threading.get_ident()
        task = asyncio.ensure_future(e5.embed("query", ["hello"]))
        for _ in range(5):  # the loop stays responsive while encode() is blocked
            await asyncio.sleep(0)
        gate.set()
        out = await task
        return loop_thread, out

    loop_thread, out = run(scenario())
    assert stub.thread is not None and stub.thread != loop_thread
    assert out[0].shape == (384,)


def test_e5_rejects_over_512_tokens() -> None:
    from evidencerag.adapters.embedders.e5 import InputTooLongError

    with pytest.raises(InputTooLongError):
        run(E5Embedder(model=_StubModel()).embed("passage", ["w " * 600]))


_SCRIPT = (
    "import asyncio, sys\n"
    "from evidencerag.adapters.embedders.e5 import E5Embedder\n"
    "v = asyncio.run(E5Embedder().embed('passage', ['hello world']))[0]\n"
    "sys.stdout.write(v.tobytes().hex())\n"
)


@pytest.mark.model
def test_two_processes_byte_identical() -> None:
    outs = [
        subprocess.run(
            [sys.executable, "-I", "-c", _SCRIPT], capture_output=True, text=True, check=True
        ).stdout
        for _ in range(2)
    ]
    assert outs[0] and outs[0] == outs[1]
