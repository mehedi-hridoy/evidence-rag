"""Daily limits, small uploads and erasing on the public demo (ADR-0069 §5-§7)."""

import asyncio
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from chat_helpers import rows, running, scalar, seed_index, send, wait_status
from fakes import make_pdf, slow_parser
from fastapi.testclient import TestClient

from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import purge as purge_repo
from evidencerag.adapters.storage.db import Pool, create_pool
from evidencerag.domain.visitor import Visitor
from evidencerag.interfaces.api.app import create_app
from evidencerag.services import sweep as sweep_service
from evidencerag.services.errors import DailyLimit, RateLimited, UploadAbandoned
from evidencerag.services.ingest import IncomingFile, ingest_documents
from evidencerag.services.pacing import PassagePacer
from evidencerag.services.quota import Kind, Meter, Quota, limit_message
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
    "chunk_tokens": 32,
    "chunk_overlap_tokens": 0,
    **{
        f"rate_limit_{name}_per_min": 100_000
        for name in ("messages_global", "messages", "uploads", "builds", "other")
    },
}
# 12:00 Pacific (PDT), 12 hours left. Far ahead, so the sweep at start keeps its counts.
NOON = datetime(2030, 6, 10, 19, 0, tzinfo=UTC)


def demo_client(db_url: str, **overrides: Any) -> TestClient:
    settings = Settings(database_url=db_url, llm_fake_delay_s=0.0, **{**DEMO, **overrides})
    return TestClient(create_app(settings))


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def words(n: int, tag: str = "w") -> str:
    """n distinct words; with chunk_tokens=32 and no overlap, ceil(n / 32) passages."""
    return " ".join(f"{tag}{i}" for i in range(n))


def collection(c: TestClient, headers: dict[str, str] = A, name: str = "mine") -> str:
    return str(ok(c.post("/api/v1/collections", json={"name": name}, headers=headers), 201)["id"])


def upload(
    c: TestClient, coll: str, text: str, headers: dict[str, str] = A, name: str = "f.md"
) -> Any:
    return c.post(
        f"/api/v1/collections/{coll}/documents",
        files=[("files", (name, text.encode(), "text/plain"))],
        headers=headers,
    )


def build(c: TestClient, coll: str, headers: dict[str, str] = A) -> Any:
    started = ok(c.post(f"/api/v1/collections/{coll}/index-builds", headers=headers), 202)
    deadline = time.monotonic() + 30
    while True:
        got = ok(c.get(f"/api/v1/index-builds/{started['id']}", headers=headers))
        if got["status"] != "building":
            return got
        assert time.monotonic() < deadline
        time.sleep(0.03)


def chat(c: TestClient, coll: str, headers: dict[str, str] = A) -> str:
    r = c.post("/api/v1/conversations", json={"collection_id": coll}, headers=headers)
    return str(ok(r, 201)["id"])


def ask(c: TestClient, conversation: str, headers: dict[str, str] = A, **extra: str) -> Any:
    r = c.post(
        f"/api/v1/conversations/{conversation}/messages",
        json={"content": "How do path parameters work?"},
        headers={**headers, **extra},
    )
    if r.status_code == 202:
        c.get(f"/api/v1/generations/{r.json()['generation_id']}/events", headers=headers)
    return r


def used(db_url: str, kind: str, scope: str = "site") -> int:
    query = "SELECT COALESCE(sum(used), 0) FROM usage WHERE kind = %s AND scope = %s"
    return int(scalar(db_url, query, kind, scope))


def execute(db_url: str, query: str, *params: Any) -> None:
    with psycopg.connect(db_url) as conn:
        conn.execute(query, params)  # type: ignore[call-overload]


def mark_sample(db_url: str, coll: str) -> None:
    execute(db_url, "UPDATE collections SET owner = 'sample' WHERE id = %s", coll)


@contextmanager
def pool_for(db_url: str) -> Iterator[Any]:
    """Run coroutines against a fresh pool: ``run(lambda pool: ...)``."""

    def run(work: Any) -> Any:
        async def main() -> Any:
            pool: Pool = create_pool(db_url)
            await pool.open()
            try:
                return await work(pool)
            finally:
                await pool.close()

        return asyncio.run(main())

    yield run


# --- the counter ---------------------------------------------------------------------------


async def _charge(pool: Pool, quota: Quota, visitor: Visitor, kind: Kind, n: int = 1) -> str:
    try:
        async with pool.connection() as conn, conn.transaction():
            await quota.charge(conn, visitor, kind, n)
    except DailyLimit as exc:
        return exc.message
    return ""


def who(owner: str, network: str = "n1") -> Visitor:
    return Visitor(owner=owner, network=network)


@pytest.mark.parametrize("kind", ["questions", "passages", "files", "items"])
def test_each_scope_stops_at_its_edge_and_a_refusal_counts_nowhere(
    migrated_db_url: str, kind: Kind
) -> None:
    quota = Quota({kind: (2, 3, 4)}, questions_per_min=1000, clock=lambda: NOON)

    async def work(pool: Pool) -> list[str]:
        visitors = [
            who("a"),
            who("a"),
            who("a"),  # own 2 of 2 used
            who("b"),
            who("b"),  # network 3 of 3 used
            who("c", "n2"),
            who("d", "n3"),  # site 4 of 4 used
        ]
        return [await _charge(pool, quota, v, kind) for v in visitors]

    with pool_for(migrated_db_url) as run:
        got = run(work)
    assert [bool(m) for m in got] == [False, False, True, False, True, False, True]
    assert "You have used today's 2" in got[2]
    assert "people on your network have used today's 3" in got[4]
    assert "for everyone together" in got[6]
    assert all(m.endswith("in 12 hours.") for m in got if m)
    assert used(migrated_db_url, kind, "owner") == used(migrated_db_url, kind, "network") == 4
    assert used(migrated_db_url, kind) == 4


def test_messages() -> None:
    assert limit_message("questions", "owner", limit=20, used=20, wanted=1, seconds=5 * 3600) == (
        "You have used today's 20 questions. You can ask again in 5 hours."
    )
    assert limit_message("passages", "owner", limit=120, used=80, wanted=60, seconds=90) == (
        "This needs 60 passages of new text, and only 40 are left of your 120 passages of new"
        " text for today. You can add files again in 2 minutes."
    )


def test_last_free_question_under_concurrency(migrated_db_url: str) -> None:
    quota = Quota({"questions": (100, 100, 5)}, questions_per_min=1000)

    async def work(pool: Pool) -> list[str]:
        await _charge(pool, quota, who("x", "nx"), "questions", 4)
        return await asyncio.gather(
            *(_charge(pool, quota, who(f"o{i}", f"n{i % 3}"), "questions") for i in range(25))
        )

    with pool_for(migrated_db_url) as run:
        got = run(work)
    assert got.count("") == 1
    assert used(migrated_db_url, "questions") == 5
    assert used(migrated_db_url, "questions", "owner") == 5


def test_per_minute_cap_counts_only_accepted_questions(migrated_db_url: str) -> None:
    quota = Quota({"questions": (1, 100, 100)}, questions_per_min=2)

    async def work(pool: Pool) -> None:
        assert await _charge(pool, quota, who("a"), "questions") == ""
        for _ in range(5):  # over the daily limit: no place of the minute is taken
            assert await _charge(pool, quota, who("a"), "questions")
        assert await _charge(pool, quota, who("b"), "questions") == ""
        with pytest.raises(RateLimited):
            await _charge(pool, quota, who("c"), "questions")

    with pool_for(migrated_db_url) as run:
        run(work)
    assert used(migrated_db_url, "questions") == 2


@pytest.mark.parametrize(
    ("at", "back"),
    [
        (datetime(2026, 6, 11, 6, 59, tzinfo=UTC), "in 1 minute."),  # 23:59 PDT
        (datetime(2026, 3, 8, 9, 0, tzinfo=UTC), "in 22 hours."),  # spring forward: 23 h day
        (datetime(2026, 11, 1, 8, 0, tzinfo=UTC), "in 24 hours."),  # 01:00 PDT of a 25 h day
    ],
)
def test_time_left_in_the_pacific_day(migrated_db_url: str, at: datetime, back: str) -> None:
    quota = Quota({"files": (1, 9, 9)}, questions_per_min=1, clock=lambda: at)

    async def work(pool: Pool) -> str:
        await _charge(pool, quota, who("a"), "files")
        return await _charge(pool, quota, who("a"), "files")

    with pool_for(migrated_db_url) as run:
        assert run(work).endswith(back)


# --- over HTTP ------------------------------------------------------------------------------


def test_questions_replay_regenerate_day_change_and_restart(migrated_db_url: str) -> None:
    sample = str(seed_index(migrated_db_url))
    mark_sample(migrated_db_url, sample)
    limits = {"demo_limit_questions": [2, 10, 10]}
    with demo_client(migrated_db_url, **limits) as c:
        quota = c.app.state.quota  # type: ignore[attr-defined]
        quota.clock = lambda: NOON
        talk = chat(c, sample)
        first = ok(ask(c, talk, **{"Idempotency-Key": "k1"}), 202)
        again = ok(ask(c, talk, **{"Idempotency-Key": "k1"}), 202)
        assert again["generation_id"] == first["generation_id"]
        other_content = c.post(
            f"/api/v1/conversations/{talk}/messages",
            json={"content": "something else"},
            headers={**A, "Idempotency-Key": "k1"},
        )
        assert other_content.status_code == 409
        assert c.post(f"/api/v1/conversations/{talk}/messages", json={}, headers=A).status_code
        assert used(migrated_db_url, "questions") == 1
        regenerate = f"/api/v1/messages/{first['assistant_message_id']}/regenerate"
        redo = ok(c.post(regenerate, headers={**A, "Idempotency-Key": "r1"}), 202)
        c.get(f"/api/v1/generations/{redo['generation_id']}/events", headers=A)
        assert used(migrated_db_url, "questions") == 2

        before = rows(migrated_db_url, "SELECT count(*) FROM messages")
        for response in (ask(c, talk), c.post(regenerate, headers=A)):
            assert response.status_code == 429
            assert response.headers["retry-after"] == str(12 * 3600)
            assert response.json() == {
                "error": {
                    "code": "daily_limit",
                    "message": "You have used today's 2 questions. You can ask again in 12 hours.",
                    "retryable": False,
                }
            }
        assert rows(migrated_db_url, "SELECT count(*) FROM messages") == before
        # At the limit, a repeat of an accepted request still gets its answer.
        assert ok(ask(c, talk, **{"Idempotency-Key": "k1"}), 202)
        replay = c.post(regenerate, headers={**A, "Idempotency-Key": "r1"})
        assert ok(replay, 202)["generation_id"] == redo["generation_id"]
    with demo_client(migrated_db_url, **limits) as c:  # a restart forgets nothing
        c.app.state.quota.clock = lambda: NOON  # type: ignore[attr-defined]
        assert ask(c, talk).status_code == 429
        c.app.state.quota.clock = lambda: NOON + timedelta(days=1)  # type: ignore[attr-defined]
        assert ask(c, talk).status_code == 202


def test_two_requests_for_the_last_question(migrated_db_url: str) -> None:
    sample = str(seed_index(migrated_db_url))
    mark_sample(migrated_db_url, sample)
    with running(migrated_db_url, **{**DEMO, "demo_limit_questions": [9, 9, 1]}) as srv:
        clients = [srv.client() for _ in range(6)]
        headers = [{"X-Visitor": f"{i:02x}" * 32} for i in range(6)]
        chats = [
            ok(c.post("/conversations", json={"collection_id": sample}, headers=h), 201)["id"]
            for c, h in zip(clients, headers, strict=True)
        ]
        gate = threading.Barrier(6)

        def go(i: int) -> int:
            gate.wait()
            return send(clients[i], chats[i], **headers[i]).status_code

        with ThreadPoolExecutor(6) as threads:
            statuses = sorted(threads.map(go, range(6)))
        assert statuses == [202, 429, 429, 429, 429, 429]
        assert used(migrated_db_url, "questions") == 1
        assert scalar(migrated_db_url, "SELECT count(*) FROM generations") == 1


def test_new_collections_and_chats_are_counted_together(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url, demo_limit_items=[2, 10, 10]) as c:
        coll = collection(c)
        chat(c, coll)
        before = rows(migrated_db_url, "SELECT count(*) FROM collections")
        for r in (
            c.post("/api/v1/collections", json={"name": "x"}, headers=A),
            c.post("/api/v1/conversations", json={"collection_id": coll}, headers=A),
        ):
            assert r.status_code == 429
            assert "2 new collections and chats" in r.json()["error"]["message"]
        assert rows(migrated_db_url, "SELECT count(*) FROM collections") == before
        assert scalar(migrated_db_url, "SELECT count(*) FROM conversations") == 1
        collection(c, B)


def test_files_are_counted_and_duplicates_and_refusals_are_free(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url, demo_limit_files=[2, 10, 10]) as c:
        coll = collection(c)
        ok(upload(c, coll, words(10, "one")))
        ok(upload(c, coll, words(10, "one")))  # the same file again
        assert upload(c, coll, "x", name="f.exe").status_code == 415
        ok(upload(c, coll, words(10, "two")))
        assert used(migrated_db_url, "files") == 2
        refused = upload(c, coll, words(10, "three"))
        assert refused.status_code == 429  # refused before it is read
        assert "today's 2 files" in refused.json()["error"]["message"]
        assert scalar(migrated_db_url, "SELECT count(*) FROM documents") == 2
        assert used(migrated_db_url, "files") == 2


def test_too_long_uploads_store_and_cost_nothing(migrated_db_url: str) -> None:
    limits = {
        "demo_max_passages_per_file": 3,
        "demo_max_pdf_pages": 1,
        "demo_max_file_bytes": 100_000,
    }
    with demo_client(migrated_db_url, **limits) as c:
        coll = collection(c)
        url = f"/api/v1/collections/{coll}/documents"
        two = [("files", (f"{i}.md", b"hello there", "text/plain")) for i in range(2)]
        pdf = [("files", ("p.pdf", make_pdf(["one page", "two pages"]), "application/pdf"))]
        for response, message in (
            (
                upload(c, coll, words(97)),
                "The demo takes files of at most 3 passages (about 1 pages); this one has 4.",
            ),
            (
                upload(c, coll, "a " * 60_000),  # over the file limit, inside the request limit
                "The demo takes files of at most 0.0953674 MB.",
            ),
            (upload(c, coll, "a " * 200_000), "The demo takes files of at most 0.0953674 MB."),
            (c.post(url, files=two, headers=A), "The demo takes one file at a time."),
            (
                c.post(url, files=pdf, headers=A),
                "The demo takes shorter files. This PDF has 2 pages and the limit is 1 pages; "
                "split it and upload the parts",
            ),
        ):
            assert response.status_code == 413, response.text
            assert response.json() == {
                "error": {"code": "too_long_for_demo", "message": message, "retryable": False}
            }
        assert scalar(migrated_db_url, "SELECT count(*) FROM documents") == 0
        assert used(migrated_db_url, "files") == 0
        ok(upload(c, coll, words(96)))  # exactly 3 passages


def test_a_slow_duplicate_or_too_long_file_is_counted(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with demo_client(migrated_db_url, demo_max_passages_per_file=3) as c:
        coll = collection(c)
        ok(upload(c, coll, words(10, "one")))
        monkeypatch.setattr("evidencerag.services.ingest.FREE_READ_S", 0.0)
        ok(upload(c, coll, words(10, "one")))
        assert used(migrated_db_url, "files") == 2
        assert upload(c, coll, words(97)).status_code == 413
        assert used(migrated_db_url, "files") == 3


def test_build_charges_only_new_passages_and_a_refused_build_says_why(
    migrated_db_url: str,
) -> None:
    with demo_client(migrated_db_url, demo_limit_passages=[3, 10, 10]) as c:
        coll = collection(c)
        ok(upload(c, coll, words(64, "one")))  # 2 passages
        done = build(c, coll)
        assert (done["status"], done["error"], done["error_code"]) == ("ready", None, None)
        assert used(migrated_db_url, "passages") == 2
        second = ok(upload(c, coll, words(64, "two")))["documents"][0]["id"]
        vectors = scalar(migrated_db_url, "SELECT count(*) FROM embeddings")
        refused = build(c, coll)
        assert (refused["status"], refused["error_code"]) == ("failed", "daily_limit")
        assert refused["error"].startswith(
            "This needs 2 passages of new text, and only 1 are left of your 3"
        )
        assert used(migrated_db_url, "passages") == 2
        assert scalar(migrated_db_url, "SELECT count(*) FROM embeddings") == vectors
        # The old build still answers, and the file that did not fit can be removed.
        assert ok(c.get(f"/api/v1/index-builds/{done['id']}", headers=A))["active"]
        ok(c.delete(f"/api/v1/collections/{coll}/documents/{second}", headers=A), 204)
        ok(upload(c, coll, words(20, "tri")))  # 1 passage: exactly the last one
        assert build(c, coll)["status"] == "ready"
        assert used(migrated_db_url, "passages") == 3


def test_other_build_failures_say_something_plain(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url) as c:
        coll = collection(c)
        ok(upload(c, coll, words(10)))

        async def boom(*_: object) -> None:
            raise RuntimeError("secret provider reply")

        c.app.state.index_builds._embedder.embed_passages = boom  # type: ignore[attr-defined]
        got = build(c, coll)
        assert (got["status"], got["error_code"]) == ("failed", "failed")
        assert got["error"] == (
            "The files could not be prepared for questions. Try again in a few minutes."
        )


def test_embedding_is_paced(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    async def work() -> None:
        pace = PassagePacer(60, clock=lambda: now[0], sleep=sleep)
        for _ in range(3):
            await pace(20)  # 60 in the first minute
        assert sleeps == []
        now[0] = 10.0
        await pace(20)  # waits until the first batch is a minute old
        assert sleeps == [50.0]

    asyncio.run(work())


def test_demo_build_embeds_in_batches_of_twenty(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url) as c:
        coll = collection(c)
        ok(upload(c, coll, words(32 * 45)))
        jobs = c.app.state.index_builds  # type: ignore[attr-defined]
        sizes: list[int] = []
        real = jobs._embedder.embed_passages

        async def spy(texts: list[str]) -> Any:
            sizes.append(len(texts))
            return await real(texts)

        jobs._embedder.embed_passages = spy
        assert build(c, coll)["status"] == "ready"
    assert sizes == [20, 20, 5]


def test_a_collection_that_no_day_could_build_is_refused_at_upload(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url, demo_limit_passages=[3, 10, 10]) as c:
        coll = collection(c)
        ok(upload(c, coll, words(64, "one")))
        refused = upload(c, coll, words(64, "two"))  # 4 passages without vectors
        assert refused.status_code == 413
        assert refused.json()["error"] == {
            "code": "too_long_for_demo",
            "message": "These files make 4 passages and the demo takes 3 a day. Remove a file"
            " from this collection, or start a new chat with fewer files.",
            "retryable": False,
        }
        assert scalar(migrated_db_url, "SELECT count(*) FROM documents") == 1
        assert used(migrated_db_url, "files") == 1
        ok(upload(c, coll, words(32, "tri")))  # exactly 3
        assert build(c, coll)["status"] == "ready"
        ok(upload(c, coll, words(96, "four")))  # those three have vectors now: 3 more fit


def test_build_over_the_whole_day_says_remove_a_file_and_no_hours(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url, demo_limit_passages=[3, 10, 10]) as c:
        coll = collection(c)
        ok(upload(c, coll, words(64, "one")))
        c.app.state.passage_cap = None  # type: ignore[attr-defined]  # as two uploads at once would
        ok(upload(c, coll, words(64, "two")))
        got = build(c, coll)
        assert got["error_code"] == "daily_limit"
        assert got["error"] == (
            "These files make 4 passages and the demo takes 3 a day. Remove a file from this"
            " collection, or start a new chat with fewer files."
        )


def test_a_passage_of_endless_spaces_is_refused(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url) as c:
        coll = collection(c)
        refused = upload(c, coll, "hello" + " " * 9000 + "there")
        assert refused.status_code == 413
        assert "more than 8,000 characters" in refused.json()["error"]["message"]
        assert used(migrated_db_url, "files") == 0


def test_a_read_that_times_out_counts_the_file(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url, demo_parse_timeout_s=0.001) as c:
        coll = collection(c)
        pdf = [("files", ("p.pdf", make_pdf(["one page"]), "application/pdf"))]
        got = c.post(f"/api/v1/collections/{coll}/documents", files=pdf, headers=A)
        assert got.status_code == 422, got.text
        assert used(migrated_db_url, "files") == 1
        assert used(migrated_db_url, "files", "owner") == 1


def test_an_abandoned_read_counts_the_file(migrated_db_url: str) -> None:
    visitor = who("v:" + "0" * 64)
    quota = Quota({"files": (5, 5, 5)}, questions_per_min=1)

    async def gone() -> None:
        await asyncio.sleep(0.2)

    async def work(pool: Pool) -> None:
        async with pool.connection() as conn, conn.transaction():
            coll = await collections_repo.insert(conn, "c", owner=visitor.owner)
        with pytest.raises(UploadAbandoned):
            await ingest_documents(
                pool,
                {".pdf": slow_parser},
                coll.id,
                [IncomingFile(filename="a.pdf", data=b"%PDF-")],
                abandoned=gone,
                meter=Meter(quota, visitor),
            )

    with pool_for(migrated_db_url) as run:
        run(work)
    assert used(migrated_db_url, "files") == 1


def test_give_back_stays_on_the_charged_day_and_never_goes_below_zero(
    migrated_db_url: str,
) -> None:
    now = [NOON]
    quota = Quota({"files": (9, 9, 9)}, questions_per_min=1, clock=lambda: now[0])

    async def work(pool: Pool) -> None:
        async with pool.connection() as conn, conn.transaction():
            receipt = await quota.charge(conn, who("a"), "files")
        assert receipt is not None
        now[0] = NOON + timedelta(days=1)
        async with pool.connection() as conn, conn.transaction():
            await quota.charge(conn, who("a"), "files")
            await quota.refund(conn, receipt, 5)

    with pool_for(migrated_db_url) as run:
        run(work)
    assert rows(migrated_db_url, "SELECT used FROM usage WHERE scope = 'site' ORDER BY day") == [
        (0,),
        (1,),
    ]


def test_five_questions_in_any_minute() -> None:
    now = [0.0]
    quota = Quota({}, questions_per_min=5, monotonic=lambda: now[0])
    for t in (0, 1, 2, 3, 4):
        now[0] = t
        quota._take_a_place_in_the_minute()
    for t in (5, 30, 59.9):
        now[0] = t
        with pytest.raises(RateLimited):
            quota._take_a_place_in_the_minute()
    now[0] = 60.0  # the first one is a minute old
    quota._take_a_place_in_the_minute()
    with pytest.raises(RateLimited) as refused:
        quota._take_a_place_in_the_minute()
    assert refused.value.retry_after_s == 1


@pytest.mark.parametrize("demo", [True, False])
def test_alive_answers_without_a_database(demo: bool, capsys: pytest.CaptureFixture[str]) -> None:
    settings = {**(DEMO if demo else {}), "access_keys": "k" * 20}
    app = create_app(
        Settings(database_url="postgresql://x:x@localhost:1/x", db_timeout_s=0.2, **settings)
    )
    with TestClient(app) as c:
        capsys.readouterr()
        for _ in range(3):
            assert ok(c.get("/api/v1/alive")) == {"status": "ok"}
    assert '"path": "/api/v1/alive"' not in capsys.readouterr().out


# --- erasing -------------------------------------------------------------------------------

TEXT_TABLES = (
    "collections",
    "documents",
    "chunks",
    "conversations",
    "messages",
    "generations",
    "traces",
    "golden_drafts",
    "llm_cache",
    "pipeline_configs",
    "index_builds",
)


def holding(db_url: str, marker: str) -> list[str]:
    """Tables with a row that contains ``marker``."""
    return [
        t
        for t in TEXT_TABLES
        if scalar(db_url, f"SELECT count(*) FROM {t} x WHERE x::text ILIKE %s", f"%{marker}%")
    ]


def everything(db_url: str) -> dict[str, int]:
    tables = (*TEXT_TABLES, "citations", "llm_calls", "index_build_documents", "embeddings")
    return {t: scalar(db_url, f"SELECT count(*) FROM {t}") for t in tables}


def make_space(c: TestClient, headers: dict[str, str], tag: str, sample: str) -> dict[str, str]:
    """A collection with a built file, a chat on it and a chat on the sample, all marked ``tag``."""
    coll = collection(c, headers, f"{tag} folder")
    ok(upload(c, coll, f"{tag} path parameters " + words(40, tag), headers, f"{tag}.md"))
    assert build(c, coll, headers)["status"] == "ready"
    talks = [chat(c, coll, headers), chat(c, sample, headers)]
    for talk in talks:
        r = c.post(
            f"/api/v1/conversations/{talk}/messages",
            json={"content": f"{tag} how do path parameters work?"},
            headers=headers,
        )
        c.get(f"/api/v1/generations/{ok(r, 202)['generation_id']}/events", headers=headers)
    return {"collection": coll, "own_chat": talks[0], "sample_chat": talks[1]}


def age(db_url: str, coll: str, days: float) -> None:
    """Make a collection, its files and every chat that used it or its owner's chats that old."""
    then = datetime.now(UTC) - timedelta(days=days)
    owner = scalar(db_url, "SELECT owner FROM collections WHERE id = %s", coll)
    execute(db_url, "UPDATE collections SET created_at = %s WHERE id = %s", then, coll)
    execute(db_url, "UPDATE documents SET created_at = %s WHERE collection_id = %s", then, coll)
    execute(db_url, "UPDATE conversations SET last_activity_at = %s WHERE owner = %s", then, owner)


def run_sweep(db_url: str, **kwargs: Any) -> Any:
    with pool_for(db_url) as run:
        return run(lambda pool: sweep_service.sweep(pool, **kwargs))


@pytest.fixture
def sample(migrated_db_url: str) -> str:
    ident = str(seed_index(migrated_db_url))
    mark_sample(migrated_db_url, ident)
    return ident


def test_sweep_removes_every_row_of_an_expired_space_and_nothing_else(
    migrated_db_url: str, sample: str
) -> None:
    db = migrated_db_url
    operator = str(seed_index(db, docs=["operator text about path parameters"]))
    execute(db, "UPDATE collections SET created_at = now() - interval '100 days'")
    execute(db, "UPDATE documents SET created_at = now() - interval '100 days'")
    with demo_client(db) as c:
        kept = make_space(c, B, "keepme", sample)
        gone = make_space(c, A, "goneme", sample)
    assert set(holding(db, "goneme")) >= {
        "collections",
        "documents",
        "conversations",
        "messages",
        "traces",
    }
    age(db, gone["collection"], 6.9)
    assert run_sweep(db).conversations == 0
    age(db, gone["collection"], 7.1)
    vectors = scalar(db, "SELECT count(*) FROM embeddings")
    mine = scalar(
        db,
        "SELECT count(DISTINCT c.text_hash) FROM chunks c JOIN index_builds b ON b.id = c.build_id"
        " WHERE b.collection_id = %s",
        gone["collection"],
    )
    kept_counts = {
        cid: scalar(db, "SELECT count(*) FROM messages WHERE conversation_id = %s", cid)
        for cid in (kept["own_chat"], kept["sample_chat"])
    }
    usage_before = rows(db, "SELECT * FROM usage ORDER BY scope, subject, kind")

    report = run_sweep(db)

    assert (report.conversations, report.collections, report.failed) == (2, 1, 0)
    assert holding(db, "goneme") == []
    assert scalar(db, "SELECT count(*) FROM embeddings") == vectors - mine
    assert set(holding(db, "keepme")) >= {"collections", "documents", "conversations", "traces"}
    for cid, n in kept_counts.items():
        assert scalar(db, "SELECT count(*) FROM messages WHERE conversation_id = %s", cid) == n
    for ident in (sample, operator):
        assert scalar(db, "SELECT count(*) FROM documents WHERE collection_id = %s", ident)
    assert rows(db, "SELECT * FROM usage ORDER BY scope, subject, kind") == usage_before
    # Nothing left dangling.
    assert scalar(db, "SELECT count(*) FROM traces") == scalar(
        db, "SELECT count(trace_id) FROM generations"
    )
    assert run_sweep(db).collections == 0


def test_accounts_keep_thirty_days(migrated_db_url: str, sample: str) -> None:
    db = migrated_db_url
    with demo_client(db) as c:
        space = make_space(c, A, "account", sample)
    owner = "g:" + "0" * 64
    for table in ("collections", "conversations"):
        execute(db, f"UPDATE {table} SET owner = %s WHERE owner LIKE 'v:%%'", owner)
    age(db, space["collection"], 29)
    assert run_sweep(db).conversations == 0
    age(db, space["collection"], 31)
    report = run_sweep(db)
    assert (report.conversations, report.collections) == (2, 1)


def test_a_running_answer_is_not_deleted_and_one_failure_stops_nothing(
    migrated_db_url: str, sample: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = migrated_db_url
    with demo_client(db) as c:
        one = make_space(c, A, "one", sample)
        two = make_space(c, B, "two", sample)
    age(db, one["collection"], 8)
    age(db, two["collection"], 8)
    execute(
        db,
        "UPDATE generations SET status = 'streaming', finished_at = NULL"
        " WHERE conversation_id = %s",
        one["own_chat"],
    )
    broken = uuid.UUID(two["own_chat"])
    real = purge_repo.purge_conversation

    async def failing(conn: Any, ident: uuid.UUID, now: datetime | None) -> bool:
        if ident == broken:
            await conn.execute("DELETE FROM citations")  # must be rolled back
            raise RuntimeError("boom")
        return await real(conn, ident, now)

    monkeypatch.setattr(purge_repo, "purge_conversation", failing)
    cited = scalar(db, "SELECT count(*) FROM citations")
    report = run_sweep(db)
    assert report.failed == 1
    assert report.conversations == 2  # the two chats on the sample
    assert report.collections == 0  # each still has a chat
    assert scalar(db, "SELECT count(*) FROM conversations") == 2
    assert 0 < scalar(db, "SELECT count(*) FROM citations") <= cited


def test_old_counts_and_orphan_vectors_go(migrated_db_url: str, sample: str) -> None:
    db = migrated_db_url
    for days in (0, 1, 2, 40):
        execute(
            db,
            "INSERT INTO usage VALUES ((now() AT TIME ZONE 'America/Los_Angeles')::date - %s,"
            " 'network', '203.0.113.7', 'files', 1)",
            days,
        )
    orphan = (
        "INSERT INTO embeddings (model, revision, text_hash, vector, created_at)"
        " SELECT model, revision, %s, vector, now() - make_interval(days => %s)"
        " FROM embeddings LIMIT 1"
    )
    execute(db, orphan, "old-orphan", 3)
    execute(db, orphan, "new-orphan", 0)
    execute(
        db,
        "UPDATE embeddings SET created_at = now() - interval '9 days' WHERE length(text_hash) = 64",
    )
    used_vectors = scalar(db, "SELECT count(*) FROM embeddings WHERE length(text_hash) = 64")
    run_sweep(db)
    assert scalar(db, "SELECT count(*) FROM usage") == 2
    assert rows(db, "SELECT text_hash FROM embeddings WHERE length(text_hash) < 64") == [
        ("new-orphan",)
    ]
    assert scalar(db, "SELECT count(*) FROM embeddings") == used_vectors + 1


def test_sweep_runs_at_start_in_demo_mode_only(migrated_db_url: str, sample: str) -> None:
    db = migrated_db_url
    with demo_client(db) as c:
        space = make_space(c, A, "goneme", sample)
    age(db, space["collection"], 8)
    with TestClient(create_app(Settings(database_url=db))):
        time.sleep(0.5)
    assert holding(db, "goneme")
    with demo_client(db):
        deadline = time.monotonic() + 15
        while holding(db, "goneme"):
            assert time.monotonic() < deadline
            time.sleep(0.05)


def test_delete_my_data(migrated_db_url: str, sample: str) -> None:
    db = migrated_db_url
    with demo_client(db) as c:
        make_space(c, B, "keepme", sample)
        mine = make_space(c, A, "goneme", sample)
        counts = rows(db, "SELECT * FROM usage ORDER BY scope, subject, kind")
        assert c.delete("/api/v1/my-data").status_code == 401
        ok(c.delete("/api/v1/my-data", headers=A), 204)
        assert ok(c.get("/api/v1/conversations", headers=A))["items"] == []
        assert [i["id"] for i in ok(c.get("/api/v1/collections", headers=A))["items"]] == [sample]
        assert c.get(f"/api/v1/conversations/{mine['own_chat']}", headers=A).status_code == 404
        assert len(ok(c.get("/api/v1/conversations", headers=B))["items"]) == 2
        assert rows(db, "SELECT * FROM usage ORDER BY scope, subject, kind") == counts
    report = run_sweep(db)
    assert (report.conversations, report.collections, report.failed) == (2, 1, 0)
    assert holding(db, "goneme") == []
    assert holding(db, "keepme")


def test_delete_my_data_cancels_a_running_answer(migrated_db_url: str, sample: str) -> None:
    with running(migrated_db_url, llm_fake_delay_s=0.5, **DEMO) as srv:
        http = srv.client()
        talk = ok(http.post("/conversations", json={"collection_id": sample}, headers=A), 201)
        generation = ok(send(http, talk["id"], **A), 202)["generation_id"]
        ok(http.delete("/my-data", headers=A), 204)
        wait_status(migrated_db_url, generation, {"cancelled"})


def test_preflight_allows_delete_my_data(migrated_db_url: str) -> None:
    with demo_client(migrated_db_url) as c:
        r = c.options(
            "/api/v1/my-data",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "DELETE",
                "Access-Control-Request-Headers": "x-visitor",
            },
        )
    assert r.status_code == 200
    assert "DELETE" in r.headers["access-control-allow-methods"]
    assert "x-visitor" in r.headers["access-control-allow-headers"].lower()


def test_triggers_still_protect_without_the_flag_and_the_operators_data(
    migrated_db_url: str, sample: str
) -> None:
    db = migrated_db_url
    with demo_client(db) as c:
        make_space(c, A, "x", sample)
    for query, flag in (
        ("DELETE FROM traces", False),
        ("DELETE FROM chunks", False),
        ("DELETE FROM index_builds WHERE status = 'ready'", False),
        # With the flag: a sample's build is still immutable.
        (f"DELETE FROM chunks WHERE build_id IN"
         f" (SELECT id FROM index_builds WHERE collection_id = '{sample}')", True),
        (f"DELETE FROM index_builds WHERE collection_id = '{sample}'", True),
    ):  # fmt: skip
        with psycopg.connect(db) as conn, pytest.raises(psycopg.errors.IntegrityError):
            if flag:
                conn.execute("SET LOCAL evidencerag.purge = 'on'")
            conn.execute(query)  # type: ignore[call-overload]


def test_demo_off_has_no_limits_no_counts_and_no_my_data(migrated_db_url: str) -> None:
    tiny = {f"demo_limit_{k}": [1, 1, 1] for k in ("questions", "passages", "files", "items")}
    settings = Settings(
        database_url=migrated_db_url,
        llm_fake_delay_s=0.0,
        demo_max_passages_per_file=1,
        demo_max_file_bytes=10,
        **tiny,  # type: ignore[arg-type]
    )
    with TestClient(create_app(settings)) as c:
        coll = str(ok(c.post("/api/v1/collections", json={"name": "a"}), 201)["id"])
        ok(c.post("/api/v1/collections", json={"name": "b"}), 201)
        two = [("files", (f"{i}.md", words(600, f"d{i}").encode(), "text/plain")) for i in (0, 1)]
        ok(c.post(f"/api/v1/collections/{coll}/documents", files=two))
        ok(c.post(f"/api/v1/collections/{coll}/index-builds"), 202)
        assert c.delete("/api/v1/my-data").status_code == 404
        assert c.delete("/api/v1/my-data", headers=A).status_code == 404
        assert len(ok(c.get("/api/v1/collections"))["items"]) == 2
    assert scalar(migrated_db_url, "SELECT count(*) FROM usage") == 0
