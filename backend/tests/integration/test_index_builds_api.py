import asyncio
import time
import uuid
from collections.abc import Iterator, Sequence
from typing import Any

import psycopg
import pytest
from fakes import fake_parser
from fastapi.testclient import TestClient

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

TEXT = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"


@pytest.fixture
def api(migrated_db_url: str) -> Iterator[TestClient]:
    settings = Settings(
        database_url=migrated_db_url, embedder="fake", chunk_tokens=5, chunk_overlap_tokens=1
    )
    with TestClient(create_app(settings, parsers={".md": fake_parser})) as c:
        yield c


def _collection(c: TestClient) -> str:
    return str(c.post("/api/v1/collections", json={"name": "c"}).json()["id"])


def _upload(c: TestClient, cid: str, name: str = "a.md", text: str = TEXT) -> None:
    r = c.post(f"/api/v1/collections/{cid}/documents", files=[("files", (name, text.encode()))])
    assert r.status_code == 200


def _wait(c: TestClient, build_id: str, want: str = "ready") -> dict[str, Any]:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        body: dict[str, Any] = c.get(f"/api/v1/index-builds/{build_id}").json()
        if body["status"] != "building":
            assert body["status"] == want, body
            return body
        time.sleep(0.05)
    raise AssertionError("build did not finish")


def _active(url: str, cid: str) -> str | None:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT active_build_id::text FROM collections WHERE id = %s", (cid,))
        found = row.fetchone()
    assert found is not None
    return found[0]  # type: ignore[no-any-return]


def test_start_poll_ready_and_active(api: TestClient, migrated_db_url: str) -> None:
    cid = _collection(api)
    _upload(api, cid)

    r = api.post(f"/api/v1/collections/{cid}/index-builds")

    assert r.status_code == 202
    started = r.json()
    assert started["status"] == "building"
    assert started["chunker_config"]["chunk_tokens"] == 5  # default from settings
    done = _wait(api, started["id"])
    assert done["id"] == started["id"] and done["active"] is True
    assert done["finished_at"] is not None
    assert _active(migrated_db_url, cid) == started["id"]
    listed = api.get(f"/api/v1/collections/{cid}/index-builds").json()["items"]
    assert [b["id"] for b in listed] == [started["id"]]
    assert listed[0]["active"] is True


def test_body_overrides_chunk_config(api: TestClient) -> None:
    cid = _collection(api)
    _upload(api, cid)

    r = api.post(
        f"/api/v1/collections/{cid}/index-builds", json={"chunk_tokens": 32, "overlap_tokens": 0}
    )

    assert r.status_code == 202
    assert r.json()["chunker_config"]["chunk_tokens"] == 32
    assert r.json()["chunker_config"]["overlap_tokens"] == 0
    _wait(api, r.json()["id"])


def test_concurrent_start_is_409(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    original = FakeEmbedder.embed

    async def slow(self: FakeEmbedder, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        await asyncio.sleep(0.6)
        return await original(self, kind, texts)

    monkeypatch.setattr(FakeEmbedder, "embed", slow)
    cid = _collection(api)
    _upload(api, cid)

    first = api.post(f"/api/v1/collections/{cid}/index-builds")
    second = api.post(f"/api/v1/collections/{cid}/index-builds")

    assert first.status_code == 202
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "build_in_progress"
    assert set(second.json()["error"]) == {"code", "message", "retryable"}
    _wait(api, first.json()["id"])
    # Once finished, a new start is allowed again (returns the existing identical build).
    assert api.post(f"/api/v1/collections/{cid}/index-builds").status_code == 202


def test_second_collection_build_is_rejected_at_cap(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = FakeEmbedder.embed

    async def slow(self: FakeEmbedder, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        await asyncio.sleep(0.6)
        return await original(self, kind, texts)

    monkeypatch.setattr(FakeEmbedder, "embed", slow)
    one = _collection(api)
    two = str(api.post("/api/v1/collections", json={"name": "d"}).json()["id"])
    _upload(api, one)
    _upload(api, two)

    first = api.post(f"/api/v1/collections/{one}/index-builds")
    second = api.post(f"/api/v1/collections/{two}/index-builds")

    assert first.status_code == 202
    assert second.status_code == 409  # max_concurrent_builds defaults to 1 per process
    assert second.json()["error"]["code"] == "build_in_progress"
    _wait(api, first.json()["id"])
    assert api.post(f"/api/v1/collections/{two}/index-builds").status_code == 202


def test_empty_collection_is_422(api: TestClient) -> None:
    cid = _collection(api)

    r = api.post(f"/api/v1/collections/{cid}/index-builds")

    assert r.status_code == 422
    assert r.json()["error"]["code"] == "collection_empty"


def test_unknown_collection_and_build_are_404(api: TestClient) -> None:
    missing = uuid.uuid4()
    assert api.post(f"/api/v1/collections/{missing}/index-builds").status_code == 404
    assert api.get(f"/api/v1/collections/{missing}/index-builds").status_code == 404
    r = api.get(f"/api/v1/index-builds/{missing}")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "build_not_found"


@pytest.mark.parametrize(
    "body",
    [
        {"chunk_tokens": 501},
        {"chunk_tokens": 0},
        {"chunk_tokens": 1},
        {"chunk_tokens": 31},
        {"chunk_tokens": 40, "overlap_tokens": 40},
    ],
)
def test_invalid_chunk_config_is_422(api: TestClient, body: dict[str, int]) -> None:
    cid = _collection(api)
    _upload(api, cid)

    r = api.post(f"/api/v1/collections/{cid}/index-builds", json=body)

    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def _heading_parser(data: bytes) -> Any:
    from evidencerag.domain.document import ParsedDocument, Section

    text = data.decode("utf-8")
    cut = text.index("# B")
    return ParsedDocument(
        text=text,
        sections=(
            Section(heading_path=("A",), start=0, end=cut),
            Section(heading_path=("B",), start=cut, end=len(text)),
        ),
        parser_version="fake-h1",
    )


def test_structure_chunker_build(migrated_db_url: str) -> None:
    settings = Settings(database_url=migrated_db_url, embedder="fake")
    with TestClient(create_app(settings, parsers={".md": _heading_parser})) as c:
        cid = _collection(c)
        _upload(c, cid, text="# A\none two\n# B\nthree four five")
        fixed = c.post(f"/api/v1/collections/{cid}/index-builds", json={}).json()
        _wait(c, fixed["id"])
        r = c.post(
            f"/api/v1/collections/{cid}/index-builds",
            json={"chunker": "structure", "chunk_tokens": 50, "overlap_tokens": 0},
        )
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["chunker_config"]["name"] == "structure"
        assert body["chunker_config"]["version"] == "structure-2"
        assert body["chunker_config"] != fixed["chunker_config"]  # identity differs
        _wait(c, body["id"])
        with psycopg.connect(migrated_db_url) as conn:
            rows = conn.execute(
                "SELECT heading_path FROM chunks WHERE build_id = %s ORDER BY ord",
                (body["id"],),
            ).fetchall()
        assert [tuple(r[0]) for r in rows] == [("A",), ("B",)]
        bad = c.post(f"/api/v1/collections/{cid}/index-builds", json={"chunker": "nope"})
        assert bad.status_code == 422
