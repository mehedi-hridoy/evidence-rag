import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from uuid import UUID

import pytest

from evidencerag.core.events import Event, MessageDelta
from evidencerag.domain.ids import ChunkId, IndexBuildId
from evidencerag.domain.pipeline import ChatConfig
from evidencerag.domain.trace import ContextStage, GenerateStage, Hit, Trace, VectorStage
from evidencerag.interfaces.api import sse
from evidencerag.interfaces.api.cursor import InvalidCursor, decode_keyset, encode_keyset

# --- ChatConfig ---


def test_chat_config_defaults_and_roundtrip() -> None:
    cfg = ChatConfig.from_body({"model": "m"}, "h")
    assert (cfg.retrieval_k, cfg.budget_tokens, cfg.history_max_turns) == (20, 2000, 6)
    assert (cfg.history_max_tokens, cfg.max_output_tokens, cfg.temperature) == (1000, 600, 0.0)
    assert ChatConfig.from_body(cfg.to_body(), "h") == cfg


@pytest.mark.parametrize(
    "body",
    [
        {},  # model missing
        {"model": "m", "extra": 1},
        {"model": "m", "retrieval_k": "20"},
        {"model": "m", "retrieval_k": True},
        {"model": "m", "retrieval_k": 0},
        {"model": "m", "temperature": "hot"},
        {"model": 3},
    ],
)
def test_chat_config_is_strict(body: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ChatConfig.from_body(body, "h")


# --- Trace.generate ---


def _trace(total_ms: float, first: float | None) -> Trace:
    return Trace(
        origin="chat",
        build_id=IndexBuildId(UUID(int=1)),
        config_hash="h",
        query="q",
        vector=VectorStage(hits=(Hit(chunk=ChunkId(UUID(int=2)), rank=1, score=0.5),), ms=1.0),
        context=ContextStage(chunks=(ChunkId(UUID(int=2)),), history_turns=0, dropped_turns=0,
                             tokens=3),
        generate=GenerateStage(
            model="m",
            finish_reason="stop",
            output_chars=10,
            first_token_ms=first,
            total_ms=total_ms,
        ),
    )  # fmt: skip


def test_generate_stage_roundtrip_and_timings_excluded_from_det_hash() -> None:
    a, b = _trace(10.0, 2.0), _trace(99.0, None)
    assert Trace.from_json(a.to_json()) == a
    assert Trace.from_json(b.to_json()) == b
    assert a.det_hash() == b.det_hash()
    c = _trace(10.0, 2.0)
    assert c.generate is not None
    other = replace(
        c,
        generate=GenerateStage(
            model="m", finish_reason="length", output_chars=10, first_token_ms=2.0, total_ms=10.0
        ),
    )
    assert other.det_hash() != a.det_hash()


# --- SSE ---


def test_sse_encode_bytes() -> None:
    assert (
        sse.encode(3, "message.delta", {"text": "Path "})
        == b'id: 3\nevent: message.delta\ndata: {"seq":3,"text":"Path "}\n\n'
    )
    assert (
        sse.encode(1, "x", {"text": "a\nb"})
        == b'id: 1\nevent: x\ndata: {"seq":1,"text":"a\\nb"}\n\n'
    )


def test_sse_heartbeat_has_no_id() -> None:
    assert sse.heartbeat() == b"event: heartbeat\ndata: {}\n\n"


def test_event_stream_emits_heartbeats_while_idle_and_keeps_the_source_alive() -> None:
    async def source() -> AsyncIterator[tuple[int, Event]]:
        await asyncio.sleep(0.12)
        yield 1, MessageDelta(text="a")
        await asyncio.sleep(0.12)
        yield 2, MessageDelta(text="b")

    async def collect() -> list[bytes]:
        return [frame async for frame in sse.event_stream(source(), 0.05)]

    frames = asyncio.run(collect())
    kinds = [f.split(b"\n")[0] for f in frames]
    assert kinds.count(b"event: heartbeat") >= 2
    ids = [f for f in frames if f.startswith(b"id: ")]
    assert [f.split(b"\n")[0] for f in ids] == [b"id: 1", b"id: 2"]  # nothing lost to a timeout


# --- keyset cursor ---


def test_keyset_cursor_roundtrip_and_rejects_garbage() -> None:
    from datetime import UTC, datetime

    ts = datetime(2026, 12, 12, 1, 2, 3, 456789, tzinfo=UTC)
    uid = UUID(int=7)
    assert decode_keyset(encode_keyset(ts, uid)) == (ts, uid)
    for bad in ("", "!!", "bm9wZQ", encode_keyset(ts, uid)[:-2]):
        with pytest.raises(InvalidCursor):
            decode_keyset(bad)
