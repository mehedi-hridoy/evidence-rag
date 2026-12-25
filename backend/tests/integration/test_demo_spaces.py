"""Private spaces of the public demo (ADR-0069): what one visitor adds, no other can reach."""

import asyncio
import json
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from chat_helpers import read_events, rows, running, scalar, seed_index, send, wait_status
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from evidencerag.adapters.storage.db import create_pool
from evidencerag.interfaces.api import demo
from evidencerag.interfaces.api.access import client_network, parse_networks
from evidencerag.interfaces.api.app import create_app
from evidencerag.interfaces.api.demo import DEMO_ROUTES, Access
from evidencerag.interfaces.cli import app as cli
from evidencerag.services import collections as collections_service
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

SECRET_A, SECRET_B = "a1" * 32, "b2" * 32
A, B = {"X-Visitor": SECRET_A}, {"X-Visitor": SECRET_B}
DEMO: dict[str, Any] = {
    "demo": True,
    "expose_docs": False,
    "rate_limit_enabled": True,
    "trusted_proxies": ["10.0.0.0/8"],
    "demo_questions_per_min": 100_000,
    **{
        f"rate_limit_{name}_per_min": 100_000
        for name in ("messages_global", "messages", "uploads", "builds", "other")
    },
}
TABLES = (
    "collections",
    "documents",
    "index_builds",
    "conversations",
    "messages",
    "generations",
    "traces",
    "pipeline_configs",
    "golden_drafts",
)


def demo_client(db_url: str, **overrides: Any) -> TestClient:
    settings = Settings(database_url=db_url, llm_fake_delay_s=0.0, **{**DEMO, **overrides})
    return TestClient(create_app(settings))


def mark_sample(db_url: str, ref: str, *, sample: bool = True) -> None:
    async def main() -> None:
        pool = create_pool(db_url)
        await pool.open()
        try:
            await collections_service.set_sample(pool, ref, sample=sample)
        finally:
            await pool.close()

    asyncio.run(main())


def snapshot(db_url: str) -> dict[str, list[str]]:
    return {t: sorted(str(r) for r in rows(db_url, f"SELECT * FROM {t}")) for t in TABLES}


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def wait_build(c: TestClient, build_id: str, headers: dict[str, str]) -> None:
    deadline = time.monotonic() + 30
    while ok(c.get(f"/api/v1/index-builds/{build_id}", headers=headers))["status"] != "ready":
        assert time.monotonic() < deadline
        time.sleep(0.05)


def ask(c: TestClient, conversation: str, headers: dict[str, str]) -> dict[str, str]:
    """Send a question, wait for the answer; returns the ids of the turn."""
    sent = ok(
        c.post(
            f"/api/v1/conversations/{conversation}/messages",
            json={"content": "How do path parameters work?"},
            headers=headers,
        ),
        202,
    )
    generation = sent["generation_id"]
    events = c.get(f"/api/v1/generations/{generation}/events", headers=headers)
    assert events.status_code == 200
    listed = ok(
        c.get(f"/api/v1/messages/{sent['assistant_message_id']}/generations", headers=headers)
    )
    assert listed["items"][0]["status"] == "completed"
    return {
        "conversation_id": conversation,
        "message_id": sent["assistant_message_id"],
        "assistant_message_id": sent["assistant_message_id"],
        "generation_id": generation,
        "trace_id": listed["items"][0]["trace_id"],
    }


@dataclass
class World:
    client: TestClient
    db_url: str
    sample: str
    own: dict[str, str]  # everything A made
    on_sample: dict[str, str]  # A's chat on the sample
    b_collection: str

    def a_ids(self) -> set[str]:
        return set(self.own.values()) | (set(self.on_sample.values()) - {self.sample})


@pytest.fixture
def world(migrated_db_url: str) -> Iterator[World]:
    sample = str(seed_index(migrated_db_url))
    mark_sample(migrated_db_url, sample)
    with demo_client(migrated_db_url) as c:
        coll = ok(c.post("/api/v1/collections", json={"name": "A secret"}, headers=A), 201)["id"]
        upload = ok(
            c.post(
                f"/api/v1/collections/{coll}/documents",
                files=[("files", ("secret.md", b"Path parameters are A's secret.", "text/plain"))],
                headers=A,
            )
        )
        build = ok(c.post(f"/api/v1/collections/{coll}/index-builds", headers=A), 202)["id"]
        wait_build(c, build, A)
        chat = ok(c.post("/api/v1/conversations", json={"collection_id": coll}, headers=A), 201)
        own = {
            "collection_id": coll,
            "document_id": upload["documents"][0]["id"],
            "build_id": build,
            **ask(c, chat["id"], A),
        }
        chat = ok(c.post("/api/v1/conversations", json={"collection_id": sample}, headers=A), 201)
        on_sample = {"collection_id": sample, **ask(c, chat["id"], A)}
        b_coll = ok(c.post("/api/v1/collections", json={"name": "B"}, headers=B), 201)["id"]
        yield World(c, migrated_db_url, sample, own, on_sample, b_coll)


def openapi_routes(client: TestClient) -> set[tuple[str, str]]:
    paths = client.app.openapi()["paths"]  # type: ignore[attr-defined]
    assert all(p.startswith("/api/v1/") for p in paths)
    return {(m.upper(), p.removeprefix("/api/v1")) for p, ops in paths.items() for m in ops}


BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("PATCH", "/collections/{collection_id}"): {"json": {"name": "stolen"}},
    ("POST", "/collections/{collection_id}/documents"): {
        "files": [("files", ("x.md", b"intruder", "text/plain"))]
    },
    ("POST", "/index-builds/{build_id}/similarities"): {"json": {"query": "secret"}},
    ("PATCH", "/conversations/{conversation_id}"): {"json": {"title": "stolen"}},
    ("POST", "/conversations/{conversation_id}/messages"): {"json": {"content": "tell me"}},
}
QUERIES = {
    "/documents/{document_id}/passages": "?start=0&end=5",
    "/collections/{collection_id}": "?with_contents=true",
}


def call(c: TestClient, key: tuple[str, str], ids: dict[str, str], headers: dict[str, str]) -> Any:
    method, path = key
    query = QUERIES.get(path, "") if method in ("GET", "DELETE") else ""
    return c.request(
        method, "/api/v1" + path.format(**ids) + query, headers=headers, **BODIES.get(key, {})
    )


def shape(response: Any, ids: dict[str, str]) -> tuple[int, str]:
    text = response.text
    for name, ident in ids.items():
        text = text.replace(ident, f"<{name}>")
    return response.status_code, text


def test_every_route_is_listed_and_every_listed_route_exists(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url) as c:
        assert openapi_routes(c) == set(DEMO_ROUTES)


def test_another_visitor_gets_exactly_what_a_random_id_gets(world: World) -> None:
    c = world.client
    with_ids = [k for k in DEMO_ROUTES if "{" in k[1] and "{run_id}" not in k[1]]
    before = snapshot(world.db_url)
    for key in with_ids:
        names = [part[1:-1] for part in key[1].split("/") if part.startswith("{")]
        for source in (world.own, world.on_sample):
            if not all(n in source for n in names):
                continue
            theirs = {n: source[n] for n in names}
            if source is world.on_sample and set(names) == {"collection_id"}:
                continue  # the sample itself is everybody's
            random = {n: str(uuid.uuid4()) for n in names}
            got = call(c, key, theirs, B)
            assert shape(got, theirs) == shape(call(c, key, random, B), random), key
            assert got.status_code == 404, (key, got.text)
    # Ids mixed under a collection B may use: a random document's answer, or nothing.
    key = ("DELETE", "/collections/{collection_id}/documents/{document_id}")
    for coll in (world.b_collection, world.sample):
        theirs = {"collection_id": coll, "document_id": world.own["document_id"]}
        random = {"collection_id": coll, "document_id": str(uuid.uuid4())}
        assert shape(call(c, key, theirs, B), theirs) == shape(call(c, key, random, B), random)
    for coll_key in (("POST", "/conversations"),):
        their, rand = world.own["collection_id"], str(uuid.uuid4())
        got = c.post("/api/v1/conversations", json={"collection_id": their}, headers=B)
        missing = c.post("/api/v1/conversations", json={"collection_id": rand}, headers=B)
        assert shape(got, {"c": their}) == shape(missing, {"c": rand}), coll_key
        assert got.status_code == 404
    assert snapshot(world.db_url) == before


def test_the_owner_still_reaches_their_own(world: World) -> None:
    for key, access in DEMO_ROUTES.items():
        if key[0] != "GET" or "{" not in key[1] or access is Access.CLOSED:
            continue
        for source in (world.own, world.on_sample):
            names = [part[1:-1] for part in key[1].split("/") if part.startswith("{")]
            if all(n in source for n in names):
                got = call(world.client, key, source, A)
                assert got.status_code == 200, (key, got.text)


def test_no_list_or_search_shows_anothers_ids(world: World) -> None:
    c = world.client
    own_chat = ok(
        c.post("/api/v1/conversations", json={"collection_id": world.sample}, headers=B), 201
    )["id"]
    urls = [
        "/api/v1/collections",
        "/api/v1/conversations",
        "/api/v1/conversations?q=path",
        f"/api/v1/conversations?collection_id={world.sample}",
        f"/api/v1/conversations?collection_id={world.own['collection_id']}",
        f"/api/v1/collections/{world.sample}/documents",
        f"/api/v1/collections/{world.sample}/index-builds",
    ]
    for url in urls:
        text = c.get(url, headers=B).text
        assert not [i for i in world.a_ids() if i in text and url.find(i) < 0], url
    mine = ok(c.get("/api/v1/conversations", headers=B))["items"]
    assert [m["id"] for m in mine] == [own_chat]
    listed = ok(c.get("/api/v1/collections", headers=B))["items"]
    assert {i["id"]: i["sample"] for i in listed} == {
        world.sample: True,
        world.b_collection: False,
    }
    found = ok(c.get("/api/v1/conversations?q=path", headers=A))["items"]
    assert {i["id"] for i in found} == {
        world.own["conversation_id"],
        world.on_sample["conversation_id"],
    }


def test_samples_are_read_only(world: World) -> None:
    c, sample = world.client, world.sample
    document = str(
        scalar(world.db_url, "SELECT id FROM documents WHERE collection_id = %s LIMIT 1", sample)
    )
    before = snapshot(world.db_url)
    ids = {"collection_id": sample, "document_id": document}
    writes = [
        k for k, access in DEMO_ROUTES.items() if access is Access.OWN and "{collection_id}" in k[1]
    ]
    assert len(writes) == 5
    for key in writes:
        got = call(c, key, ids, B)
        assert got.status_code == 403, (key, got.text)
        assert got.json()["error"]["code"] == "samples_read_only"
    assert snapshot(world.db_url) == before
    ok(c.get(f"/api/v1/documents/{document}/passages?start=0&end=5", headers=B))


def test_unmarking_a_sample_hides_the_chats_on_it_until_it_is_marked_again(world: World) -> None:
    c, ids = world.client, world.on_sample
    chat_routes = [
        k
        for k, access in DEMO_ROUTES.items()
        if access is not Access.CLOSED
        and "{" in k[1]
        and "{collection_id}" not in k[1]
        and all(part[1:-1] in ids for part in k[1].split("/") if part.startswith("{"))
    ]
    assert len(chat_routes) >= 8

    def listed(query: str = "") -> set[str]:
        return {i["id"] for i in ok(c.get(f"/api/v1/conversations{query}", headers=A))["items"]}

    mark_sample(world.db_url, world.sample, sample=False)
    before = snapshot(world.db_url)
    for key in chat_routes:
        assert call(c, key, ids, A).status_code == 404, key
    assert snapshot(world.db_url) == before
    assert listed() == listed("?q=path") == {world.own["conversation_id"]}

    mark_sample(world.db_url, world.sample)
    assert listed() == {world.own["conversation_id"], ids["conversation_id"]}
    ask(c, ids["conversation_id"], A)


@pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
def test_a_body_nested_too_deep_is_refused(migrated_db_url: str, content_type: str) -> None:
    with demo_client(migrated_db_url) as c:
        got = c.post(
            "/api/v1/conversations",
            content="[" * 200_000,
            headers={**A, "Content-Type": content_type},
        )
    assert 400 <= got.status_code < 500, got.text


def test_closed_routes_and_refused_settings(world: World) -> None:
    c, own = world.client, world.own
    ids = {**own, "run_id": str(uuid.uuid4())}
    for key, access in DEMO_ROUTES.items():
        if access is Access.CLOSED:
            got = call(c, key, ids, A)
            assert (got.status_code, got.json()["error"]["code"]) == (404, "not_found"), key
    config = str(scalar(world.db_url, "SELECT id FROM pipeline_configs LIMIT 1"))
    builds = f"/api/v1/collections/{own['collection_id']}/index-builds"
    before = snapshot(world.db_url)
    for url, body in (
        (
            "/api/v1/conversations",
            {"collection_id": own["collection_id"], "pipeline_config_id": config},
        ),
        (builds, {"chunk_tokens": 64}),
        (builds, {"overlap_tokens": 0}),
        (builds, {"chunker": "structure"}),
    ):
        got = c.post(url, json=body, headers=A)
        assert got.status_code == 422, got.text
        assert "not_available_in_demo" in got.json()["error"]["message"]
    assert snapshot(world.db_url) == before
    ok(c.post(builds, json={"chunker": "fixed"}, headers=A), 202)


def test_the_same_idempotency_key_never_replays_across_visitors(world: World) -> None:
    c = world.client
    sent = []
    for headers in (A, B):
        chat = ok(
            c.post("/api/v1/conversations", json={"collection_id": world.sample}, headers=headers),
            201,
        )["id"]
        r = c.post(
            f"/api/v1/conversations/{chat}/messages",
            json={"content": "How do path parameters work?"},
            headers={**headers, "Idempotency-Key": "same-key"},
        )
        sent.append(ok(r, 202)["generation_id"])
        c.get(f"/api/v1/generations/{sent[-1]}/events", headers=headers)
    assert sent[0] != sent[1]


def test_unlisted_and_unknown_id_routes_are_closed(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(Settings(database_url=migrated_db_url, **DEMO))

    async def handler() -> dict[str, str]:
        return {"leak": "yes"}

    async def with_path_id(thing_id: uuid.UUID) -> dict[str, str]:
        return {"leak": "yes"}

    async def with_query_id(document: uuid.UUID) -> dict[str, str]:
        return {"leak": "yes"}

    app.add_api_route("/api/v1/unlisted", handler)
    app.add_api_route("/api/v1/things/{thing_id}", with_path_id)
    app.add_api_route("/api/v1/by-query", with_query_id)
    for path in ("/things/{thing_id}", "/by-query"):
        monkeypatch.setitem(demo.DEMO_ROUTES, ("GET", path), Access.READ)  # type: ignore[arg-type]
    with TestClient(app) as c:
        ident = uuid.uuid4()
        for url in ("unlisted", f"things/{ident}", f"by-query?document={ident}"):
            assert c.get(f"/api/v1/{url}", headers=A).status_code == 404, url


def test_live_stream_and_cancel_are_refused_to_others(migrated_db_url: str) -> None:
    sample = str(seed_index(migrated_db_url))
    mark_sample(migrated_db_url, sample)
    with running(migrated_db_url, llm_fake_delay_s=0.5, **DEMO) as srv:
        http = srv.client()
        a = {"X-Visitor": SECRET_A}
        chat = ok(http.post("/conversations", json={"collection_id": sample}, headers=a), 201)
        generation = ok(send(http, chat["id"], **a), 202)["generation_id"]
        for method, tail in (("GET", "events"), ("POST", "cancel")):
            random = str(uuid.uuid4())
            got = http.request(method, f"/generations/{generation}/{tail}", headers=B)
            missing = http.request(method, f"/generations/{random}/{tail}", headers=B)
            assert got.status_code == 404
            assert got.text.replace(generation, "x") == missing.text.replace(random, "x")
        status = scalar(migrated_db_url, "SELECT status FROM generations WHERE id = %s", generation)
        assert status == "streaming"  # it was refused while running, and B stopped nothing
        ok(http.post(f"/generations/{generation}/cancel", headers=a))
        wait_status(migrated_db_url, generation, {"cancelled"})
        http.headers.update(a)
        assert read_events(http, generation)[-1].event == "generation.cancelled"


def test_demo_over_an_existing_database_shows_none_of_it(migrated_db_url: str) -> None:
    collection = str(seed_index(migrated_db_url))
    with TestClient(create_app(Settings(database_url=migrated_db_url))) as c:
        assert ok(c.get("/api/v1/health"))["demo"] is False
        chat = ok(c.post("/api/v1/conversations", json={"collection_id": collection}), 201)["id"]
        assert len(ok(c.get("/api/v1/conversations"))["items"]) == 1
    with demo_client(migrated_db_url) as c:
        assert ok(c.get("/api/v1/health"))["demo"] is True
        assert ok(c.get("/api/v1/collections", headers=A))["items"] == []
        assert ok(c.get("/api/v1/conversations", headers=A))["items"] == []
        for url in (f"collections/{collection}/documents", f"conversations/{chat}"):
            assert c.get(f"/api/v1/{url}", headers=A).status_code == 404


@pytest.mark.parametrize(
    "value", [None, "", "ab" * 31, "ab" * 33, "AB" * 32, "zz" * 32, "ab" * 32 + " x"]
)
def test_bad_or_missing_visitor_header(migrated_db_url: str, value: str | None) -> None:
    headers = {} if value is None else {"X-Visitor": value}
    with demo_client(migrated_db_url) as c:
        got = c.get("/api/v1/collections", headers=headers)
        assert got.status_code == 401
        assert got.json()["error"]["code"] == "visitor_required"
        assert not value or value not in got.text
        assert c.get("/api/v1/health", headers=headers).status_code == 200


def test_only_a_hash_is_stored_and_the_secret_is_not_logged(
    migrated_db_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with demo_client(migrated_db_url) as c:
        made = c.post("/api/v1/collections", json={"name": "x"}, headers=A)
        assert SECRET_A not in made.text
    owner = scalar(migrated_db_url, "SELECT owner FROM collections")
    # sha256 of the 32 raw bytes 0xa1 * 32
    assert owner == "v:" + __import__("hashlib").sha256(bytes([0xA1]) * 32).hexdigest()
    out = capsys.readouterr()
    assert SECRET_A not in out.out + out.err


def test_preflight_allows_the_visitor_header(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url) as c:
        r = c.options(
            "/api/v1/collections",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-visitor",
            },
        )
    assert r.status_code == 200
    assert "x-visitor" in r.headers["access-control-allow-headers"].lower()


@pytest.mark.parametrize(
    ("bad", "names"),
    [
        ({"expose_docs": True}, "EXPOSE_DOCS"),
        ({"rate_limit_enabled": False}, "RATE_LIMIT_ENABLED"),
        ({"trusted_proxies": []}, "TRUSTED_PROXIES"),
    ],
)
def test_startup_refuses_an_unsafe_demo(bad: dict[str, Any], names: str) -> None:
    with pytest.raises(RuntimeError, match=names):
        create_app(Settings(**{**DEMO, **bad}))


@pytest.mark.parametrize(
    ("peer", "forwarded", "expected"),
    [
        ("10.0.0.1", "2001:db8:1:2:3:4:5:6", "2001:db8:1:2::/64"),
        ("203.0.113.9", "198.51.100.1", "203.0.113.9"),  # untrusted peer: header ignored
        ("10.0.0.1", "198.51.100.1", "198.51.100.1"),
    ],
)
def test_visitor_network(peer: str, forwarded: str, expected: str) -> None:
    scope = {"client": (peer, 1), "headers": [(b"x-forwarded-for", forwarded.encode())]}
    assert client_network(scope, parse_networks(["10.0.0.0/8"])) == expected


def test_a_forged_address_on_its_own_line_is_not_believed() -> None:
    lines = [(b"x-forwarded-for", b"203.0.113.9"), (b"x-forwarded-for", b"198.51.100.1, 10.0.0.7")]
    scope = {"client": ("10.0.0.1", 1), "headers": lines}
    assert client_network(scope, parse_networks(["10.0.0.0/8"])) == "198.51.100.1"


def test_samples_command(migrated_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", migrated_db_url)
    with demo_client(migrated_db_url) as c:
        # A visitor's collection, older than the operator's and with the same name.
        theirs = ok(c.post("/api/v1/collections", json={"name": "Book"}, headers=A), 201)["id"]
    with TestClient(create_app(Settings(database_url=migrated_db_url))) as c:
        mine = ok(c.post("/api/v1/collections", json={"name": "Book"}), 201)["id"]
    owner = "SELECT owner FROM collections WHERE id = %s"
    run = CliRunner().invoke

    refused = run(cli, ["samples", "mark", theirs])
    assert refused.exit_code == 1 and "visitor" in refused.output
    assert run(cli, ["samples", "mark", "Book"]).exit_code == 0
    assert scalar(migrated_db_url, owner, mine) == "sample"
    assert scalar(migrated_db_url, owner, theirs).startswith("v:")
    assert run(cli, ["samples", "unmark", mine]).exit_code == 0
    assert scalar(migrated_db_url, owner, mine) is None
    assert run(cli, ["samples", "unmark", theirs]).exit_code == 1
    for missing in ("nope", str(uuid.uuid4())):
        assert run(cli, ["samples", "mark", missing]).exit_code == 1
    assert json.dumps(rows(migrated_db_url, "SELECT count(*) FROM collections")) == "[[2]]"
