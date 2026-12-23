"""CHAT-7 gate (#77): upload, index, ask, stream, cite, persist, reload, resume (real server)."""

import time
from typing import Any

import httpx
import pytest
from chat_helpers import new_conversation, read_events, running, send, wait_status

pytestmark = pytest.mark.integration

DOC = (
    "# Path parameters\n\n"
    "Path parameters capture values from the URL. They are declared in the route path.\n\n"
    "# Query parameters\n\n"
    "Query parameters follow the question mark. They are optional by default and typed.\n"
)
QUESTION = "How do path parameters work?"


def _build_ready(client: httpx.Client) -> str:
    coll = client.post("/collections", json={"name": "gate"}).json()["id"]
    r = client.post(f"/collections/{coll}/documents", files=[("files", ("gate.md", DOC.encode()))])
    assert r.status_code == 200, r.text
    r = client.post(f"/collections/{coll}/index-builds")
    assert r.status_code == 202, r.text
    build_id = r.json()["id"]
    deadline = time.monotonic() + 30
    while True:
        build: dict[str, Any] = client.get(f"/index-builds/{build_id}").json()
        if build["status"] != "building":
            assert build["status"] == "ready", build
            return str(coll)
        assert time.monotonic() < deadline, "index build did not finish"
        time.sleep(0.05)


def test_chat_gate_ask_stream_cite_persist_reload_resume(migrated_db_url: str) -> None:
    with running(migrated_db_url, llm_fake_delay_s=0.0) as srv:
        client = srv.client()
        coll = _build_ready(client)
        conv = new_conversation(client, coll)  # type: ignore[arg-type]
        r = send(client, conv, QUESTION)
        assert r.status_code == 202, r.text
        gid = str(r.json()["generation_id"])

        # Stream: order, gap-free ids.
        frames = read_events(client, gid)
        assert [f.id for f in frames] == list(range(1, len(frames) + 1))
        types = [f.event for f in frames]
        assert types[:2] == ["generation.started", "retrieval.completed"]
        assert "message.delta" in types
        assert set(types[2:-2]) == {"message.delta"}
        # Implemented order (see test_chat_api): message.completed, then verification.completed.
        assert types[-2:] == ["message.completed", "verification.completed"]
        streamed = "".join(f.data["text"] for f in frames if f.event == "message.delta")

        # Persist + cite: citations resolve through the passages endpoint.
        wait_status(migrated_db_url, gid, {"completed"})
        page = client.get(f"/conversations/{conv}/messages").json()
        user, assistant = page["items"]
        assert (user["role"], assistant["role"]) == ("user", "assistant")
        gen = assistant["generation"]
        assert gen["status"] == "completed"
        assert gen["text"] and gen["text"] == streamed
        assert gen["citations"], "an answer from the corpus carries at least one citation"
        retrieved = {c["chunk_id"] for c in frames[1].data["chunks"]}
        for cit in gen["citations"]:
            assert cit["chunk_id"] in retrieved
            p = client.get(
                f"/documents/{cit['document_id']}/passages",
                params={"start": cit["start_char"], "end": cit["end_char"], "context": 0},
            )
            assert p.status_code == 200, p.text
            assert p.json()["text"] == DOC[cit["start_char"] : cit["end_char"]]

        # Reload: list and history survive (a fresh client stands in for a page refresh).
        fresh = srv.client()
        listed = fresh.get("/conversations").json()["items"]
        assert conv in [c["id"] for c in listed]
        again = fresh.get(f"/conversations/{conv}/messages").json()["items"]
        assert again == page["items"]


def test_chat_gate_live_generation_resumes_through_last_event_id(migrated_db_url: str) -> None:
    with running(migrated_db_url, llm_fake_delay_s=0.05) as srv:
        client = srv.client()
        coll = _build_ready(client)
        conv = new_conversation(client, coll)  # type: ignore[arg-type]
        gid = str(send(client, conv, QUESTION).json()["generation_id"])

        first = read_events(client, gid, stop_after=4)  # disconnect while still live
        assert len(first) == 4
        assert first[-1].event != "message.completed"
        rest = read_events(client, gid, last_event_id=first[-1].id)
        merged = first + rest
        assert [f.id for f in merged] == list(range(1, len(merged) + 1))  # no dupes, no gaps
        assert [f.event for f in merged].count("message.completed") == 1
        assert merged[-1].event == "verification.completed"
