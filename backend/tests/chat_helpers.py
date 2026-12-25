"""Helpers for the chat API tests: a real uvicorn server in a thread, seeding, SSE parsing."""

import asyncio
import json
import socket
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import psycopg
import uvicorn
from fakes import FakeTokenizer, content_hash, fake_parser

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage import pipeline_configs as configs_repo
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.embedding import Embedder
from evidencerag.core.llm import Message
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.document import Section
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import ChunkerSpec
from evidencerag.interfaces.api.app import create_app
from evidencerag.services import index_build as index_service
from evidencerag.settings import Settings

DOCS = [
    "Path parameters capture values from the URL. They are declared in the route path.",
    "Query parameters follow the question mark. They are optional by default and typed.",
    "Dependencies are reusable functions. FastAPI resolves them for every request made.",
]


def fat_chunker(size: int, token_count: int) -> ChunkerSpec:
    """TEST-ONLY chunker whose chunks all report ``token_count`` tokens."""

    def fn(
        *, document_id: DocumentId, text: str, sections: Sequence[Section], tokens: Any
    ) -> list[Chunk]:
        return [
            Chunk(
                document_id=document_id,
                ord=n,
                start=s,
                end=min(s + size, len(text)),
                token_count=token_count,
                heading_path=(),
                text=text[s : s + size],
            )
            for n, s in enumerate(range(0, len(text), size))
        ]

    return ChunkerSpec(name="fat-window", version="1", params={"size": size}, fn=fn)


def seed_index(
    db_url: str, *, chunker: ChunkerSpec | None = None, docs: Sequence[str] = DOCS
) -> UUID:
    """A collection with documents and an active, ready build (fake embedder). Returns its id."""
    from fakes import fake_chunker

    async def main() -> UUID:
        pool = create_pool(db_url)
        await pool.open()
        try:
            async with pool.connection() as conn, conn.transaction():
                coll = await collections_repo.insert(conn, "chat", owner=None)
                for text in docs:
                    await documents_repo.insert_or_get(
                        conn,
                        collection_id=coll.id,
                        filename=f"{content_hash(text)[:6]}.md",
                        content_hash=content_hash(text),
                        parsed=fake_parser(text.encode()),
                        language="en",
                    )
            embedder = CachedEmbedder(FakeEmbedder(), PgEmbeddingCache(pool))
            await index_service.build_index(
                pool,
                collection_id=coll.id,
                chunker=chunker or fake_chunker(40),
                tokenizer=FakeTokenizer(),
                embedder=embedder,
                activate=True,
            )
            return UUID(str(coll.id))
        finally:
            await pool.close()

    return asyncio.run(main())


def insert_config(db_url: str, name: str, body: dict[str, Any]) -> UUID:
    async def main() -> UUID:
        pool = create_pool(db_url)
        await pool.open()
        try:
            async with pool.connection() as conn, conn.transaction():
                return (await configs_repo.insert_or_get(conn, name=name, body=body)).id
        finally:
            await pool.close()

    return asyncio.run(main())


def scalar(db_url: str, query: str, *params: Any) -> Any:
    with psycopg.connect(db_url) as conn:
        row = conn.execute(query, params).fetchone()  # type: ignore[call-overload]
        return None if row is None else row[0]


def rows(db_url: str, query: str, *params: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(db_url) as conn:
        return conn.execute(query, params).fetchall()  # type: ignore[call-overload]


class RecordingLLM(FakeLLMClient):
    """The fake LLM plus the messages of its last request."""

    last_messages: list[Message]
    seeds: list[int | None]

    async def stream(self, messages: list[Message], model: str, **kwargs: Any) -> Any:
        self.last_messages = list(messages)
        if not hasattr(self, "seeds"):
            self.seeds = []
        self.seeds.append(kwargs.get("seed"))
        async for delta in super().stream(messages, model, **kwargs):
            yield delta


@dataclass
class Frame:
    id: int | None
    event: str
    data: dict[str, Any]


def parse_frames(lines: Iterator[str]) -> Iterator[Frame]:
    ident: int | None = None
    event = "message"
    data = ""
    for line in lines:
        if line == "":
            if data:
                yield Frame(ident, event, json.loads(data))
            ident, event, data = None, "message", ""
        elif line.startswith("id: "):
            ident = int(line[4:])
        elif line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            data = line[6:]


TERMINAL = {"verification.completed", "generation.cancelled", "generation.failed"}


def free_port() -> int:
    with closing(socket.socket()) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@dataclass
class Server:
    url: str
    db_url: str
    llm: RecordingLLM
    settings: Settings
    server: uvicorn.Server
    thread: threading.Thread
    app: Any
    clients: list[httpx.Client] = field(default_factory=list)

    def client(self) -> httpx.Client:
        c = httpx.Client(base_url=self.url + "/api/v1", timeout=30.0)
        self.clients.append(c)
        return c

    def stop(self) -> None:
        for c in self.clients:
            c.close()
        self.server.should_exit = True
        self.thread.join(timeout=30)


def start_server(
    db_url: str,
    *,
    llm: RecordingLLM | None = None,
    embedder: Embedder | None = None,
    **overrides: Any,
) -> Server:
    settings_kwargs: dict[str, Any] = {
        "database_url": db_url,
        "embedder": "fake",
        "llm_fake_delay_s": 0.0,
        "generation_shutdown_grace_s": 10.0,
        **overrides,
    }
    settings = Settings(**settings_kwargs)
    fake = llm or RecordingLLM(delay_s=settings.llm_fake_delay_s)
    app = create_app(settings, llm=fake, query_embedder=embedder)
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("test server did not start")
        time.sleep(0.02)
    return Server(
        url=f"http://127.0.0.1:{port}",
        db_url=db_url,
        llm=fake,
        settings=settings,
        server=server,
        thread=thread,
        app=app,
    )


@contextmanager
def running(db_url: str, **kwargs: Any) -> Iterator[Server]:
    srv = start_server(db_url, **kwargs)
    try:
        yield srv
    finally:
        srv.stop()


def new_conversation(client: httpx.Client, collection_id: UUID, **extra: Any) -> str:
    r = client.post("/conversations", json={"collection_id": str(collection_id), **extra})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def send(client: httpx.Client, conversation_id: str, content: str = "How do path parameters work?",
         **headers: str) -> httpx.Response:  # fmt: skip
    return client.post(
        f"/conversations/{conversation_id}/messages", json={"content": content}, headers=headers
    )


def read_events(
    client: httpx.Client, generation_id: str, *, last_event_id: int | None = None,
    stop_after: int | None = None,
) -> list[Frame]:  # fmt: skip
    """Read frames until the stream ends (or ``stop_after`` non-heartbeat frames)."""
    headers = {} if last_event_id is None else {"Last-Event-ID": str(last_event_id)}
    out: list[Frame] = []
    with client.stream("GET", f"/generations/{generation_id}/events", headers=headers) as r:
        assert r.status_code == 200, r.read()
        for frame in parse_frames(r.iter_lines()):
            out.append(frame)
            if (
                stop_after is not None
                and len([f for f in out if f.event != "heartbeat"]) >= stop_after
            ):
                break
    return out


def wait_status(db_url: str, generation_id: str, want: set[str], timeout_s: float = 30.0) -> str:
    deadline = time.monotonic() + timeout_s
    while True:
        status = str(scalar(db_url, "SELECT status FROM generations WHERE id = %s", generation_id))
        if status in want:
            return status
        if time.monotonic() > deadline:
            raise AssertionError(f"generation stayed {status}")
        time.sleep(0.05)
