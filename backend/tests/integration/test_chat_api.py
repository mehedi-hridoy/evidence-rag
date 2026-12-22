"""Chat API against a real server (uvicorn in a thread) with the fake LLM and fake embedder."""

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from chat_helpers import (
    RecordingLLM,
    Server,
    fat_chunker,
    insert_config,
    new_conversation,
    read_events,
    rows,
    running,
    scalar,
    seed_index,
    send,
    start_server,
    wait_status,
)

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.llm import LLMTimeoutError
from evidencerag.domain.answer import ABSTAIN_PHRASE, ABSTAIN_PHRASES

pytestmark = pytest.mark.integration


def _turn(
    srv: Server, collection: Any, content: str = "How do path parameters work?"
) -> tuple[httpx.Client, str, str]:
    client = srv.client()
    conv = new_conversation(client, collection)
    r = send(client, conv, content)
    assert r.status_code == 202, r.text
    return client, conv, str(r.json()["generation_id"])


def _gen(db: str, gid: str) -> tuple[Any, ...]:
    return rows(
        db, "SELECT status, text, finish_reason, error, trace_id, last_event_seq FROM generations"
        " WHERE id = %s", gid,
    )[0]  # fmt: skip


def test_happy_path_streams_cites_persists_and_reloads(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client, conv, gid = _turn(srv, coll)
        frames = read_events(client, gid)
        assert [f.id for f in frames] == list(range(1, len(frames) + 1))  # gap-free
        assert [f.data["seq"] for f in frames] == [f.id for f in frames]
        types = [f.event for f in frames]
        assert types[:2] == ["generation.started", "retrieval.completed"]
        assert types[-2:] == ["message.completed", "verification.completed"]
        assert set(types[2:-2]) == {"message.delta"}
        streamed = "".join(f.data["text"] for f in frames if f.event == "message.delta")
        assert frames[-2].data["text_length"] == len(streamed)

        # Reload over REST: text equals the deltas; citations resolve to the retrieved spans.
        page = client.get(f"/conversations/{conv}/messages").json()
        user, assistant = page["items"]
        assert (user["seq"], user["role"], assistant["seq"], assistant["role"]) == (
            1, "user", 2, "assistant",
        )  # fmt: skip
        gen = assistant["generation"]
        assert gen["status"] == "completed" and gen["text"] == streamed
        retrieved = {c["marker"]: c for c in frames[1].data["chunks"]}
        assert gen["citations"], "the fake cites its first two blocks"
        for cit in gen["citations"]:
            src = retrieved[cit["marker"]]
            assert (cit["chunk_id"], cit["document_id"], cit["filename"]) == (
                src["chunk_id"], src["document_id"], src["filename"],
            )  # fmt: skip
            assert (cit["start_char"], cit["end_char"]) == (src["start_char"], src["end_char"])
            passage = client.get(
                f"/documents/{cit['document_id']}/passages",
                params={"start": cit["start_char"], "end": cit["end_char"], "context": 5},
            ).json()
            assert len(passage["text"]) == cit["end_char"] - cit["start_char"]
        final = frames[-1].data["sentences"]
        assert [c["marker"] for s in final for c in s["citations"]] == [
            c["marker"] for c in gen["citations"]
        ]

        # Trace and llm_calls.
        status, text, finish, error, trace_id, last_seq = _gen(migrated_db_url, gid)
        assert (status, error, finish, last_seq) == ("completed", None, "stop", frames[-1].id)
        stages = scalar(migrated_db_url, "SELECT stages FROM traces WHERE id = %s", trace_id)
        assert set(stages) == {"rewrite", "vector", "context", "generate", "verify"}
        assert stages["verify"]["verifier"] == "fake"  # ADR-0046
        assert stages["verify"]["language"] == "en"
        assert stages["verify"]["context_languages"] == ["en"]
        assert stages["generate"]["finish_reason"] == "stop"
        assert scalar(migrated_db_url, "SELECT count(*) FROM llm_calls") == 1
        title = client.get(f"/conversations/{conv}").json()["title"]
        assert title == "How do path parameters work?"


def test_concurrent_sends_one_202_one_409(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.02) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        with ThreadPoolExecutor(2) as ex:
            results = list(ex.map(lambda _: send(client, conv), range(2)))
        codes = sorted(r.status_code for r in results)
        assert codes == [202, 409]
        loser = next(r for r in results if r.status_code == 409)
        assert loser.json()["error"]["code"] == "generation_in_progress"
        assert scalar(migrated_db_url, "SELECT count(*) FROM messages") == 2  # no stray rows
        winner = next(r for r in results if r.status_code == 202).json()["generation_id"]
        wait_status(migrated_db_url, winner, {"completed"})
        assert send(client, conv).status_code == 202  # free again after the terminal commit


def test_reconnect_with_last_event_id_has_no_gaps_or_duplicates(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.03) as srv:
        client, _, gid = _turn(srv, coll)
        first = read_events(client, gid, stop_after=5)  # then the connection is dropped
        assert len(first) == 5
        rest = read_events(client, gid, last_event_id=first[-1].id)
        merged = first + rest
        assert [f.id for f in merged] == list(range(1, len(merged) + 1))
        assert merged[-1].event == "verification.completed"
        # A reconnect after a gap in the middle of the stream: ask from seq 2.
        wait_status(migrated_db_url, gid, {"completed"})


def test_late_subscriber_gets_exactly_one_terminal_event(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client, _, gid = _turn(srv, coll)
        full = read_events(client, gid)
        wait_status(migrated_db_url, gid, {"completed"})
        time.sleep(0.2)  # let the task leave the registry
        late = read_events(client, gid)
        assert [f.event for f in late] == ["verification.completed"]
        assert late[0].id == full[-1].id == _gen(migrated_db_url, gid)[5]
        assert [(s["idx"], s["verdict"]) for s in late[0].data["sentences"]] == [
            (s["idx"], s["verdict"]) for s in full[-1].data["sentences"]
        ]
        assert [s["citations"] for s in late[0].data["sentences"]] == [
            s["citations"] for s in full[-1].data["sentences"]
        ]
        assert read_events(client, gid, last_event_id=full[-1].id) == []


def test_stop_before_first_token(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=1.5) as srv:
        client, _, gid = _turn(srv, coll)
        frames = read_events(client, gid, stop_after=2)  # started + retrieval, no token yet
        assert [f.event for f in frames] == ["generation.started", "retrieval.completed"]
        r = client.post(f"/generations/{gid}/cancel")
        assert (r.status_code, r.json()["status"]) == (200, "cancelled")
        rest = read_events(client, gid, last_event_id=2)
        assert [f.event for f in rest] == ["generation.cancelled"]
        assert rest[0].data["partial_length"] == 0
        status, text, finish, _, trace_id, _ = _gen(migrated_db_url, gid)
        assert (status, text, finish) == ("cancelled", "", "cancelled")
        stages = scalar(migrated_db_url, "SELECT stages FROM traces WHERE id = %s", trace_id)
        assert stages["generate"]["finish_reason"] == "cancelled"
        assert stages["generate"]["first_token_ms"] is None


def test_stop_mid_stream_keeps_partial_text_and_is_idempotent(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.06) as srv:
        client, conv, gid = _turn(srv, coll)
        seen = read_events(client, gid, stop_after=5)  # started, retrieval, 3 deltas
        r1 = client.post(f"/generations/{gid}/cancel")
        r2 = client.post(f"/generations/{gid}/cancel")
        assert [r1.json()["status"], r2.json()["status"]] == ["cancelled", "cancelled"]
        tail = read_events(client, gid, last_event_id=seen[-1].id)
        assert tail[-1].event == "generation.cancelled"
        deltas = [f for f in seen + tail if f.event == "message.delta"]
        text = "".join(f.data["text"] for f in deltas)
        assert tail[-1].data["partial_length"] == len(text) > 0
        status, stored, *_ = _gen(migrated_db_url, gid)
        assert (status, stored) == ("cancelled", text)
        # The next send is allowed.
        assert send(client, conv).status_code == 202


def test_stop_after_completion_is_a_noop_and_unknown_is_404(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client, _, gid = _turn(srv, coll)
        wait_status(migrated_db_url, gid, {"completed"})
        r = client.post(f"/generations/{gid}/cancel")
        assert (r.status_code, r.json()["status"]) == (200, "completed")
        assert _gen(migrated_db_url, gid)[0] == "completed"
        missing = client.post("/generations/00000000-0000-7000-8000-000000000000/cancel")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "generation_not_found"


def test_provider_failure_keeps_partial_text_and_does_not_block_the_conversation(
    migrated_db_url: str,
) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM(fail_after_tokens=3)
    with running(migrated_db_url, llm=llm) as srv:
        client, conv, gid = _turn(srv, coll)
        frames = read_events(client, gid)
        assert frames[-1].event == "generation.failed"
        assert frames[-1].data["code"] == "llm_provider_error"
        assert frames[-1].data["retryable"] is True
        deltas = [f.data["text"] for f in frames if f.event == "message.delta"]
        assert len(deltas) == 3 and frames[-1].data["partial_length"] == len("".join(deltas))
        status, text, finish, error, trace_id, _ = _gen(migrated_db_url, gid)
        assert (status, text, finish, error) == (
            "failed",
            "".join(deltas),
            "error",
            "llm_provider_error",
        )
        assert trace_id is not None
        again = send(client, conv)  # not a 409
        assert again.status_code == 202


def test_total_timeout_gives_llm_timeout(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.2, llm_total_timeout_s=0.5) as srv:
        client, _, gid = _turn(srv, coll)
        frames = read_events(client, gid)
        assert frames[-1].event == "generation.failed"
        assert frames[-1].data["code"] == "llm_timeout" and frames[-1].data["retryable"] is True
        assert _gen(migrated_db_url, gid)[3] == "llm_timeout"


def test_adapter_timeout_error_maps_to_llm_timeout(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM(fail_after_tokens=0, failure=LLMTimeoutError("first token"))
    with running(migrated_db_url, llm=llm) as srv:
        client, _, gid = _turn(srv, coll)
        assert read_events(client, gid)[-1].data["code"] == "llm_timeout"


def test_client_disconnect_does_not_stop_the_generation(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.03) as srv:
        client, conv, gid = _turn(srv, coll)
        read_events(client, gid, stop_after=3)  # hang up early
        assert (
            wait_status(migrated_db_url, gid, {"completed", "cancelled", "failed"}) == "completed"
        )
        items = client.get(f"/conversations/{conv}/messages").json()["items"]
        assert items[1]["generation"]["status"] == "completed"


def test_shutdown_marks_live_generations_interrupted(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    srv = start_server(migrated_db_url, llm_fake_delay_s=0.5)
    client, _, gid = _turn(srv, coll)
    read_events(client, gid, stop_after=2)
    srv.stop()
    status, _, _, error, trace_id, _ = _gen(migrated_db_url, gid)
    assert (status, error) == ("failed", "interrupted") and trace_id is not None


def test_startup_sweep_fails_stale_streaming_rows(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
    # Simulate a crash: a generation left streaming with no task.
    import psycopg

    with psycopg.connect(migrated_db_url, autocommit=True) as c:
        build = c.execute(
            "SELECT active_build_id FROM collections WHERE id = %s", (coll,)
        ).fetchone()
        assert build is not None
        m = c.execute(
            "INSERT INTO messages (conversation_id, seq, role) VALUES (%s, 1, 'assistant')"
            " RETURNING id", (conv,),
        ).fetchone()  # fmt: skip
        assert m is not None
        g = c.execute(
            "INSERT INTO generations (message_id, conversation_id, build_id) VALUES (%s, %s, %s)"
            " RETURNING id", (m[0], conv, build[0]),
        ).fetchone()  # fmt: skip
        assert g is not None
    with running(migrated_db_url) as srv:
        gid = str(g[0])
        assert _gen(migrated_db_url, gid)[:4] == ("failed", "", None, "interrupted")
        client = srv.client()
        late = read_events(client, gid)  # synthesized from the row
        assert [f.event for f in late] == ["generation.failed"]
        assert late[0].data["code"] == "interrupted"


def test_second_turn_sends_history_with_markers_stripped(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client, conv, gid = _turn(srv, coll, "First question about paths?")
        first = read_events(client, gid)
        answer = "".join(f.data["text"] for f in first if f.event == "message.delta")
        assert "[c1]" in answer
        wait_status(migrated_db_url, gid, {"completed"})
        r = send(client, conv, "And the second question?")
        read_events(client, str(r.json()["generation_id"]))
        msgs = srv.llm.last_messages
        assert [m.role for m in msgs] == ["system", "user", "assistant", "user"]
        assert msgs[1].content == "First question about paths?"
        assert "[c" not in msgs[2].content and msgs[2].content
        assert msgs[3].content.endswith("Question: And the second question?")
        ctx = scalar(
            migrated_db_url,
            "SELECT stages->'context'->>'history_turns' FROM generations g"
            " JOIN traces t ON t.id = g.trace_id ORDER BY g.id DESC LIMIT 1",
        )
        assert ctx == "2"


def test_no_chunk_fits_the_budget_abstains_without_calling_the_llm(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url, chunker=fat_chunker(40, token_count=50))
    cfg = insert_config(migrated_db_url, "tiny", {"model": "fake-1", "budget_tokens": 10})
    llm = RecordingLLM()
    with running(migrated_db_url, llm=llm) as srv:
        client = srv.client()
        conv = new_conversation(client, coll, pipeline_config_id=str(cfg))
        gid = str(send(client, conv).json()["generation_id"])
        frames = read_events(client, gid)
        deltas = [f.data["text"] for f in frames if f.event == "message.delta"]
        assert deltas == [ABSTAIN_PHRASE]
        assert [f for f in frames if f.event == "message.completed"][0].data["finish_reason"] == (
            "no_context"
        )
        assert frames[-1].data["sentences"][0]["citations"] == []
        assert llm.calls == 0
        assert scalar(migrated_db_url, "SELECT count(*) FROM llm_calls") == 0
        assert _gen(migrated_db_url, gid)[2] == "no_context"


def test_no_context_abstention_uses_the_bangla_phrase_for_a_bangla_question(
    migrated_db_url: str,
) -> None:
    coll = seed_index(migrated_db_url, chunker=fat_chunker(40, token_count=50))
    cfg = insert_config(migrated_db_url, "tiny-bn", {"model": "fake-1", "budget_tokens": 10})
    llm = RecordingLLM()
    with running(migrated_db_url, llm=llm) as srv:
        client = srv.client()
        conv = new_conversation(client, coll, pipeline_config_id=str(cfg))
        gid = str(send(client, conv, "বিড়াল কী খায়?").json()["generation_id"])
        frames = read_events(client, gid)
        deltas = [f.data["text"] for f in frames if f.event == "message.delta"]
        assert deltas == [ABSTAIN_PHRASES["bn"]]
        assert llm.calls == 0


def test_heartbeats_have_no_id_and_do_not_move_last_event_id(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.3, sse_heartbeat_s=0.05) as srv:
        client, _, gid = _turn(srv, coll)
        frames = read_events(client, gid)
        beats = [f for f in frames if f.event == "heartbeat"]
        real = [f for f in frames if f.event != "heartbeat"]
        assert beats and all(f.id is None and f.data == {} for f in beats)
        assert [f.id for f in real] == list(range(1, len(real) + 1))


def test_pool_of_two_connections_does_not_deadlock(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, db_pool_max=2, llm_fake_delay_s=0.02) as srv:
        client = srv.client()
        convs = [new_conversation(client, coll) for _ in range(2)]
        gids = [str(send(client, c).json()["generation_id"]) for c in convs]

        def stream(gid: str) -> str:
            return read_events(srv.client(), gid)[-1].event

        def poll(_: int) -> int:
            return srv.client().get(f"/conversations/{convs[0]}/messages").status_code

        with ThreadPoolExecutor(6) as ex:
            streams = [ex.submit(stream, g) for g in gids]
            gets = [ex.submit(poll, i) for i in range(4)]
            assert [f.result(timeout=60) for f in streams] == ["verification.completed"] * 2
            assert [f.result(timeout=60) for f in gets] == [200] * 4


def test_pagination_of_messages_and_conversations(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        for i in range(3):
            gid = str(send(client, conv, f"question {i}").json()["generation_id"])
            wait_status(migrated_db_url, gid, {"completed"})
        p1 = client.get(f"/conversations/{conv}/messages", params={"limit": 4}).json()
        assert [m["seq"] for m in p1["items"]] == [3, 4, 5, 6] and p1["next_before_seq"] == 3
        p2 = client.get(
            f"/conversations/{conv}/messages", params={"limit": 4, "before_seq": 3}
        ).json()
        assert [m["seq"] for m in p2["items"]] == [1, 2] and p2["next_before_seq"] is None

        ids = [new_conversation(client, coll, title=f"t{i}") for i in range(4)] + [conv]
        seen: list[str] = []
        cursor = None
        while True:
            params: dict[str, Any] = {"limit": 2}
            if cursor:
                params["cursor"] = cursor
            page = client.get("/conversations", params=params).json()
            seen += [c["id"] for c in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert sorted(seen) == sorted(ids) and len(seen) == len(set(seen))
        # Most recently active first: `conv` chatted before the others were created.
        assert seen == [*reversed(ids[:4]), conv]
        assert client.get("/conversations", params={"cursor": "junk"}).status_code == 422


def test_validation_and_state_errors(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        for bad in ["", "   ", "x" * 4001, "a\x00b"]:
            r = send(client, conv, bad)
            assert (r.status_code, r.json()["error"]["code"]) == (422, "validation_error")
        gid = str(send(client, conv).json()["generation_id"])
        wait_status(migrated_db_url, gid, {"completed"})
        r = client.get(f"/generations/{gid}/events", headers={"Last-Event-ID": "abc"})
        assert (r.status_code, r.json()["error"]["code"]) == (422, "validation_error")
        r = client.get(f"/generations/{gid}/events", headers={"Last-Event-ID": "-1"})
        assert r.status_code == 422
        missing = "00000000-0000-7000-8000-000000000000"
        for url in (f"/conversations/{missing}", f"/conversations/{missing}/messages"):
            assert client.get(url).json()["error"]["code"] == "conversation_not_found"
        assert send(client, missing).json()["error"]["code"] == "conversation_not_found"
        assert client.get(f"/generations/{missing}/events").json()["error"]["code"] == (
            "generation_not_found"
        )
        r = client.post("/conversations", json={"collection_id": missing})
        assert r.json()["error"]["code"] == "collection_not_found"
        r = client.post(
            "/conversations", json={"collection_id": str(coll), "pipeline_config_id": missing}
        )
        assert r.json()["error"]["code"] == "pipeline_config_not_found"
        bad_cfg = insert_config(
            migrated_db_url, "bad", {}
        )  # valid, but no model: not a chat config
        r = client.post(
            "/conversations", json={"collection_id": str(coll), "pipeline_config_id": str(bad_cfg)}
        )
        assert r.status_code == 422
        doc = scalar(migrated_db_url, "SELECT id FROM documents LIMIT 1")
        for params in ({"start": 5, "end": 2}, {"start": 0, "end": 10**6}):
            assert client.get(f"/documents/{doc}/passages", params=params).status_code == 422
        assert (
            client.get(f"/documents/{missing}/passages", params={"start": 0, "end": 1}).json()[
                "error"
            ]["code"]
            == "document_not_found"
        )


def test_collection_not_indexed(migrated_db_url: str) -> None:
    with running(migrated_db_url) as srv:
        client = srv.client()
        cid = client.post("/collections", json={"name": "empty"}).json()["id"]
        conv = new_conversation(client, cid)
        r = send(client, conv)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "collection_not_indexed")
        assert scalar(migrated_db_url, "SELECT count(*) FROM messages") == 0


class _OtherEmbedder(FakeEmbedder):
    model_id = "other-embedder"


def test_index_incompatible(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, embedder=_OtherEmbedder()) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        r = send(client, conv)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "index_incompatible")


def test_idempotency_key_replays_without_new_rows(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        first = send(client, conv, "same question", **{"Idempotency-Key": "k1"})
        again = send(client, conv, "same question", **{"Idempotency-Key": "k1"})
        assert (first.status_code, again.status_code) == (202, 202)
        assert first.json()["generation_id"] == again.json()["generation_id"]
        assert first.json()["assistant_message_id"] == again.json()["assistant_message_id"]
        assert scalar(migrated_db_url, "SELECT count(*) FROM messages") == 2
        assert scalar(migrated_db_url, "SELECT count(*) FROM generations") == 1
        other = send(client, conv, "different", **{"Idempotency-Key": "k1"})
        assert (other.status_code, other.json()["error"]["code"]) == (409, "idempotency_key_reused")


# --- CHAT-2 follow-up rewrite and CHAT-3 history cap (ADR-015) ---


class _QueryRecorder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.queries: list[str] = []

    async def embed(self, kind: Any, texts: Any) -> Any:
        if kind == "query":
            self.queries.extend(texts)
        return await super().embed(kind, texts)


def _ask(client: httpx.Client, db: str, conv: str, content: str) -> str:
    gid = str(send(client, conv, content).json()["generation_id"])
    read_events(client, gid)
    wait_status(db, gid, {"completed"})
    return gid


def _stages(db: str, gid: str) -> dict[str, Any]:
    return dict(scalar(db, "SELECT t.stages FROM generations g JOIN traces t ON t.id = g.trace_id"
                       " WHERE g.id = %s", gid))  # fmt: skip


def test_second_turn_rewrites_and_retrieves_with_the_rewritten_query(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    emb = _QueryRecorder()
    with running(migrated_db_url, embedder=emb) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        g1 = _ask(client, migrated_db_url, conv, "How do path parameters work?")
        first = _stages(migrated_db_url, g1)["rewrite"]
        assert first["skipped"] is True and first["fallback"] is False
        assert emb.queries == ["How do path parameters work?"]  # first turn: raw question
        g2 = _ask(client, migrated_db_url, conv, "and query ones?")
        rw = _stages(migrated_db_url, g2)["rewrite"]
        want = "How do path parameters work? and query ones?"  # fake: last user turn + follow-up
        assert rw["original"] == "and query ones?" and rw["rewritten"] == want
        assert rw["skipped"] is False and rw["fallback"] is False and rw["latency_ms"] >= 0
        assert emb.queries[-1] == want
        q, rewritten = rows(
            migrated_db_url,
            "SELECT t.query, t.rewritten_query FROM generations g"
            " JOIN traces t ON t.id = g.trace_id WHERE g.id = %s", g2,
        )[0]  # fmt: skip
        assert (q, rewritten) == ("and query ones?", want)
        calls = rows(
            migrated_db_url,
            "SELECT lc.stage, lc.input_tokens, lc.output_tokens, lc.cost_usd FROM llm_calls lc"
            " JOIN generations g ON g.trace_id = lc.trace_id WHERE g.id = %s ORDER BY lc.stage", g2,
        )  # fmt: skip
        assert [c[0] for c in calls] == ["generate", "rewrite"]
        assert calls[1][1] > 0 and calls[1][2] > 0 and calls[1][3] == 0.0
        # first turn is skipped: no rewrite call
        assert rows(
            migrated_db_url,
            "SELECT 1 FROM llm_calls lc JOIN generations g ON g.trace_id = lc.trace_id"
            " WHERE g.id = %s AND lc.stage = 'rewrite'", g1,
        ) == []  # fmt: skip
        # the model still sees the user's original question
        assert srv.llm.last_messages[-1].content.endswith("Question: and query ones?")


def test_rewrite_failure_falls_back_to_the_original_question(migrated_db_url: str) -> None:
    from evidencerag.core.llm import LLMProviderError

    coll = seed_index(migrated_db_url)
    emb = _QueryRecorder()
    llm = RecordingLLM(rewrite_failure=LLMProviderError("boom"))
    with running(migrated_db_url, embedder=emb, llm=llm) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        _ask(client, migrated_db_url, conv, "How do path parameters work?")
        g2 = _ask(client, migrated_db_url, conv, "and query ones?")
        rw = _stages(migrated_db_url, g2)["rewrite"]
        assert rw["fallback"] is True and rw["rewritten"] == "and query ones?"
        assert emb.queries[-1] == "and query ones?"
        assert (
            scalar(
                migrated_db_url,
                "SELECT rewritten_query FROM traces ORDER BY created_at DESC LIMIT 1",
            )
            is None
        )


@pytest.mark.parametrize("block", [{}, {"rewrite": {"enabled": False}}])
def test_rewrite_absent_or_disabled_has_no_rewrite_stage(
    migrated_db_url: str, block: dict[str, Any]
) -> None:
    coll = seed_index(migrated_db_url)
    cfg = insert_config(migrated_db_url, "norewrite", {"model": "fake-1", **block})
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll, pipeline_config_id=str(cfg))
        _ask(client, migrated_db_url, conv, "How do path parameters work?")
        g2 = _ask(client, migrated_db_url, conv, "and query ones?")
        assert "rewrite" not in _stages(migrated_db_url, g2)


def test_history_cap_drops_the_oldest_turns_and_the_trace_lists_them(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    # ceil(len/4): "Question one about paths?" = 25 chars = 7 tokens, "Short answer." = 4.
    # History u1(7) a1(4) u2(7) a2(4), cap 10: a2 fits (4), u2 would make 11 -> stop.
    cfg = insert_config(migrated_db_url, "smallhist", {"model": "fake-1", "history_max_tokens": 10})
    llm = RecordingLLM(answer="Short answer.")
    with running(migrated_db_url, llm=llm) as srv:
        client = srv.client()
        conv = new_conversation(client, coll, pipeline_config_id=str(cfg))
        _ask(client, migrated_db_url, conv, "Question one about paths?")
        _ask(client, migrated_db_url, conv, "Question two about paths?")
        g3 = _ask(client, migrated_db_url, conv, "Question three about paths?")
        ids = [
            str(r[0])
            for r in rows(migrated_db_url,
                          "SELECT id FROM messages WHERE conversation_id = %s ORDER BY seq", conv)
        ]  # fmt: skip
        ctx = _stages(migrated_db_url, g3)["context"]
        assert ctx["history_turns"] == 1 and ctx["dropped_turns"] == 3
        assert ctx["dropped_message_ids"] == ids[:3]  # u1, a1, u2: oldest first
        assert [m.role for m in llm.last_messages] == ["system", "assistant", "user"]
