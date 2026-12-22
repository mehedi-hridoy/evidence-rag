"""Workbench read API (ADR-0036) on real Postgres with a seeded set of runs.

World (run_fixtures, 300 tokens per chunk): budget 500 admits only the top-ranked chunk.
Run A rankings (test_metrics_service): q1 a0.. ; q2 a2.. ; q3 unanswerable ; q4 a1..
Run B changes the top chunk of q1 (a1) and q2 (a0); q4 unchanged.
At budget 500, theta 0.5 (recall):  A: q1 0, q2 0.5, q4 1   B: q1 1, q2 0, q4 1
  diffs (B-A): q1 +1, q2 -0.5, q4 0 -> wins 1, losses 1, ties 1; mean_a 0.5, mean_b 2/3,
  mean_diff 1/6. Hit: A q1 0, q2 1, q4 1; B q1 1, q2 0, q4 1 -> a_only 1, b_only 1, m = 2,
  p = min(1, 2 * (1 + 2) / 4) = 1.0. Questions sorted by diff: q2, q4, q1.
Run C = A's rankings for q1, q2 only (q3 pending, q4 failed). Run D has another dataset version.
"""

import json
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage import pipeline_configs as configs_repo
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import stats
from evidencerag.domain.ids import IndexBuildId
from evidencerag.domain.pipeline import normalized_config_hash
from evidencerag.domain.trace import ContextStage, Hit, Trace, VectorStage
from evidencerag.services import metrics

pytestmark = pytest.mark.integration

A_RANK = {
    "fa-001": ["a0", "a1", "a2", "b0", "a3", "b1"],
    "fa-002": ["a2", "a0", "b1", "b0", "a1", "a3"],
    "fa-003": ["a0", "a1", "a2", "a3", "b0", "b1"],
    "fa-004": ["a1", "a0", "b0", "b1", "a2", "a3"],
}
B_RANK = {
    **A_RANK,
    "fa-001": ["a1", "a0", "a2", "b0", "a3", "b1"],
    "fa-002": ["a0", "a2", "b1", "b0", "a1", "a3"],
}
RAND = uuid.UUID("00000000-0000-4000-8000-000000000999")
Q = "&budget=500&theta=0.5"


class Seed:
    a: UUID
    b: UUID
    c: UUID
    d: UUID
    traces_a: dict[str, UUID]
    chat_trace: UUID
    build_id: UUID
    cfg_b_hash: str


def golden_rows() -> list[dict[str, Any]]:
    return [
        question("fa-001", "q one", "direct", [("a.md", "beta__0002")]),
        question(
            "fa-002", "q two", "multi_passage", [("a.md", "gamma_0003"), ("b.md", "yank__0002")]
        ),
        question("fa-003", "q three", "unanswerable"),
        question("fa-004", "q four", "condition", [("a.md", "0001beta__")]),
    ]


def trace_for(world: Any, qid: str, ranking: list[str], config_hash: str) -> Trace:
    ids = [world.chunk[c] for c in ranking]
    return Trace(
        origin="eval",
        build_id=IndexBuildId(world.build_id),
        config_hash=config_hash,
        query=qid,
        vector=VectorStage(
            hits=tuple(Hit(chunk=c, rank=i + 1, score=1.0 - i / 10) for i, c in enumerate(ids)),
            ms=1.0,
        ),
        context=ContextStage(chunks=(), history_turns=0, dropped_turns=0, tokens=0),
    )


async def seed(pool: Pool, golden: GoldenSet) -> Seed:
    world = await make_world(pool, tokens_per_chunk=300)
    s = Seed()
    s.build_id = world.build_id
    body_a: dict[str, Any] = {}
    body_b = {"retrieval_k": 5}
    s.cfg_b_hash = normalized_config_hash(body_b)[1]

    async def mk(
        config_hash: str, ranking: dict[str, list[str]], *, done: tuple[str, ...], version: str
    ) -> tuple[UUID, dict[str, UUID]]:
        async with pool.connection() as conn:
            rid = await repo.create_run(
                conn,
                build_id=IndexBuildId(world.build_id),
                config_hash=config_hash,
                dataset=golden.dataset,
                dataset_version=version,
                split="dev",
                git_commit="c",
                environment={"python": "3"},
                questions=list(golden.questions),
            )
            ids = {
                q: await repo.complete_item(
                    conn, rid, q, trace_for(world, q, ranking[q], config_hash)
                )
                for q in done
            }
            return UUID(str(rid)), ids

    async with pool.connection() as conn, conn.transaction():
        await configs_repo.insert_or_get(conn, name="baseline", body=body_a)
        await configs_repo.insert_or_get(conn, name="small", body=body_b)
    ha = normalized_config_hash(body_a)[1]
    all_q = tuple(A_RANK)
    s.a, s.traces_a = await mk(ha, A_RANK, done=all_q, version="v1")
    s.b, _ = await mk(s.cfg_b_hash, B_RANK, done=all_q, version="v1")
    s.c, _ = await mk(ha, A_RANK, done=("fa-001", "fa-002"), version="v1")
    async with pool.connection() as conn:
        await repo.fail_item(conn, s.c, "fa-004", "boom")
        await conn.execute(
            "UPDATE run_items SET question_type = NULL"
            " WHERE run_id = %s AND question_id = 'fa-004'",
            (s.b,),
        )
        await repo.finish_run(conn, s.a, "completed")
    s.d, _ = await mk(ha, A_RANK, done=(), version="v2")
    for rid in (s.a, s.b, s.c):
        await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
    return s


@pytest.fixture
def seeded(migrated_db_url: str, tmp_path: Path, client: TestClient) -> Seed:
    golden = load_golden(write_golden(tmp_path, golden_rows()))
    s = run_async(migrated_db_url, lambda pool: seed(pool, golden))
    with psycopg.connect(migrated_db_url) as conn:
        # a chat trace (rewritten query) with a completed generation and one llm call
        coll = conn.execute("SELECT collection_id FROM index_builds").fetchone()
        assert coll is not None
        cfg = conn.execute("SELECT id FROM pipeline_configs LIMIT 1").fetchone()
        assert cfg is not None
        row = conn.execute(
            "SELECT id FROM chunks WHERE build_id = %s ORDER BY id LIMIT 1", (s.build_id,)
        ).fetchone()
        assert row is not None
        chunk = row[0]
        stages = json.dumps(
            {
                "vector": {"hits": [{"chunk": str(chunk), "rank": 1, "score": 0.5}], "ms": 1.0},
                "context": {
                    "chunks": [str(chunk)],
                    "history_turns": 0,
                    "dropped_turns": 0,
                    "tokens": 3,
                },
                "mystery": {"x": 1},
            }
        )
        trow = conn.execute(
            "INSERT INTO traces (origin, build_id, config_hash, query, rewritten_query, stages,"
            " schema_version, det_hash) VALUES ('chat', %s, 'h', 'and that?', 'what is a path?',"
            " %s::jsonb, 1, 'x') RETURNING id",
            (s.build_id, stages),
        ).fetchone()
        assert trow is not None
        s.chat_trace = trow[0]
        conv = conn.execute(
            "INSERT INTO conversations (collection_id, pipeline_config_id) VALUES (%s, %s)"
            " RETURNING id",
            (coll[0], cfg[0]),
        ).fetchone()
        assert conv is not None
        msg = conn.execute(
            "INSERT INTO messages (conversation_id, seq, role, content)"
            " VALUES (%s, 1, 'user', 'and that?') RETURNING id",
            (conv[0],),
        ).fetchone()
        assert msg is not None
        conn.execute(
            "INSERT INTO generations (message_id, conversation_id, build_id, trace_id, status,"
            " text, finish_reason, finished_at)"
            " VALUES (%s, %s, %s, %s, 'completed', 'It is a path.', 'stop', NOW())",
            (msg[0], conv[0], s.build_id, s.chat_trace),
        )
        conn.execute(
            "INSERT INTO llm_calls (trace_id, stage, provider, model, prompt_hash, input_tokens,"
            " output_tokens, ms, cost_usd) VALUES (%s, 'generate', 'p', 'm', 'h', 10, 5, 12.5,"
            " 0.000123)",
            (s.chat_trace,),
        )
        conn.commit()
    return s


def err(r: Any, status: int, code: str) -> None:
    assert r.status_code == status, r.text
    body = r.json()["error"]
    assert body["code"] == code
    assert body["retryable"] is False
    assert isinstance(body["message"], str)


# ---------------------------------------------------------------- /runs


def test_runs_list_pagination_and_shape(client: TestClient, seeded: Seed) -> None:
    r = client.get("/api/v1/runs?limit=3")
    assert r.status_code == 200
    page = r.json()
    assert [i["id"] for i in page["items"]] == [str(seeded.d), str(seeded.c), str(seeded.b)]
    assert page["next_cursor"] is not None
    page2 = client.get("/api/v1/runs", params={"limit": 3, "cursor": page["next_cursor"]}).json()
    assert [i["id"] for i in page2["items"]] == [str(seeded.a)]
    assert page2["next_cursor"] is None
    item = {i["id"]: i for i in page["items"]}[str(seeded.c)]
    assert item["counts"] == {"total": 4, "done": 2, "failed": 1, "pending": 1}
    assert item["config"] == {
        "hash": normalized_config_hash({})[1],
        "name": "baseline",
        "retriever": "vector",
    }
    assert item["collection"]["name"] == "c"
    assert (item["dataset"], item["dataset_version"], item["split"]) == ("fa", "v1", "dev")
    names = [m["name"] for m in item["metrics"]]
    assert names == ["recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill"]
    assert set(item) >= {"status", "created_at", "finished_at", "build_id", "git_commit"}
    a = client.get("/api/v1/runs?limit=100").json()["items"][-1]
    assert a["status"] == "completed" and a["finished_at"] is not None
    # default budget 2000, theta .5: recall = 1 for q1, q2, q4; budget_fill .9 for 4 questions
    ms = {m["name"]: m for m in a["metrics"]}
    assert ms["recall_at_budget"]["mean"] == 1.0 and ms["recall_at_budget"]["n"] == 3
    assert ms["recall_at_budget"]["params"] == {"budget": 2000, "theta": 0.5}
    assert ms["budget_fill"]["n"] == 4 and ms["budget_fill"]["mean"] == pytest.approx(0.9)
    assert ms["mrr_at_k"]["mean"] == pytest.approx((0.5 + 1 + 1) / 3)
    d = {i["id"]: i for i in page["items"]}[str(seeded.d)]
    assert all(m["mean"] is None and m["n"] == 0 for m in d["metrics"])


def test_runs_list_bad_params(client: TestClient, seeded: Seed) -> None:
    err(client.get("/api/v1/runs?limit=0"), 422, "validation_error")
    err(client.get("/api/v1/runs?limit=101"), 422, "validation_error")
    err(client.get("/api/v1/runs?cursor=garbage"), 422, "validation_error")


def test_run_detail(client: TestClient, seeded: Seed) -> None:
    r = client.get(f"/api/v1/runs/{seeded.a}?budget=500&theta=0.5")
    assert r.status_code == 200
    d = r.json()
    assert d["config"]["body"]["retrieval_k"] == 20
    assert d["environment"] == {"python": "3"}
    assert d["metric_version"] == 1
    ms = {m["name"]: m for m in d["metrics"]}
    assert ms["recall_at_budget"]["mean"] == pytest.approx(0.5)  # (0 + .5 + 1) / 3
    assert ms["budget_fill"]["mean"] == pytest.approx(0.6)
    by_type = {t["type"]: t for t in d["by_type"]}
    assert set(by_type) == {"direct", "multi_passage", "condition", "unanswerable"}
    assert by_type["direct"]["n_questions"] == 1
    rec = {m["name"]: m for m in by_type["multi_passage"]["metrics"]}["recall_at_budget"]
    assert rec["mean"] == 0.5 and rec["n"] == 1
    un = {m["name"]: m for m in by_type["unanswerable"]["metrics"]}
    assert un["recall_at_budget"]["mean"] is None and un["recall_at_budget"]["n"] == 0
    assert [s["theta"] for s in d["sensitivity"]] == [0.3, 0.5, 0.7]
    assert d["sensitivity"][2]["recall_at_budget"]["params"] == {"budget": 500, "theta": 0.7}
    assert d["sensitivity"][2]["recall_at_budget"]["mean"] == pytest.approx((0 + 0.5 + 0) / 3)


def test_run_detail_unknown_type_for_null(client: TestClient, seeded: Seed) -> None:
    d = client.get(f"/api/v1/runs/{seeded.b}").json()
    by_type = {t["type"]: t for t in d["by_type"]}
    assert "unknown" in by_type and by_type["unknown"]["n_questions"] == 1
    assert "condition" not in by_type


def test_run_detail_errors(client: TestClient, seeded: Seed) -> None:
    err(client.get(f"/api/v1/runs/{RAND}"), 404, "run_not_found")
    err(client.get("/api/v1/runs/not-a-uuid"), 422, "validation_error")
    err(client.get(f"/api/v1/runs/{seeded.a}?budget=123"), 422, "validation_error")
    err(client.get(f"/api/v1/runs/{seeded.a}?theta=0.9"), 422, "validation_error")


def test_run_items(client: TestClient, seeded: Seed) -> None:
    r = client.get(f"/api/v1/runs/{seeded.a}/items?budget=500&theta=0.5")
    assert r.status_code == 200
    items = {i["question_id"]: i for i in r.json()["items"]}
    assert list(items) == ["fa-001", "fa-002", "fa-003", "fa-004"]
    assert items["fa-001"]["values"] == {
        "recall_at_budget": 0.0,
        "hit_at_budget": 0.0,
        "mrr_at_k": 0.5,
        "budget_fill": 0.6,
    }
    q3 = items["fa-003"]
    assert q3["answerable"] is False and q3["question_type"] == "unanswerable"
    assert q3["values"]["recall_at_budget"] is None and q3["values"]["budget_fill"] == 0.6
    assert items["fa-001"]["query"] == "fa-001"
    assert items["fa-001"]["trace_id"] == str(seeded.traces_a["fa-001"])
    p1 = client.get(f"/api/v1/runs/{seeded.a}/items?limit=3").json()
    assert len(p1["items"]) == 3 and p1["next_cursor"]
    p2 = client.get(
        f"/api/v1/runs/{seeded.a}/items", params={"limit": 3, "cursor": p1["next_cursor"]}
    )
    assert [i["question_id"] for i in p2.json()["items"]] == ["fa-004"]
    assert p2.json()["next_cursor"] is None


def test_run_items_pending_failed_and_errors(client: TestClient, seeded: Seed) -> None:
    items = {
        i["question_id"]: i for i in client.get(f"/api/v1/runs/{seeded.c}/items").json()["items"]
    }
    assert items["fa-003"]["status"] == "pending" and items["fa-003"]["trace_id"] is None
    assert items["fa-003"]["query"] is None
    assert set(items["fa-003"]["values"].values()) == {None}
    assert items["fa-004"]["status"] == "failed" and items["fa-004"]["error"] == "boom"
    err(client.get(f"/api/v1/runs/{RAND}/items"), 404, "run_not_found")
    err(client.get(f"/api/v1/runs/{seeded.a}/items?limit=501"), 422, "validation_error")
    err(client.get(f"/api/v1/runs/{seeded.a}/items?cursor=%25%25"), 422, "validation_error")
    err(client.get(f"/api/v1/runs/{seeded.a}/items?budget=7"), 422, "validation_error")


# ---------------------------------------------------------------- /comparisons


def test_comparison_numbers(client: TestClient, seeded: Seed) -> None:
    r = client.get(f"/api/v1/comparisons?a={seeded.a}&b={seeded.b}{Q}")
    assert r.status_code == 200, r.text
    c = r.json()
    assert (c["n"], c["wins"], c["losses"], c["ties"]) == (3, 1, 1, 1)
    assert c["mean_a"] == pytest.approx(0.5) and c["mean_b"] == pytest.approx(2 / 3)
    assert c["mean_diff"] == pytest.approx(1 / 6)
    expected = stats.paired_bootstrap([0.0, 0.5, 1.0], [1.0, 0.0, 1.0])
    assert c["interval"] == {
        "low": expected.low,
        "high": expected.high,
        "confidence": 0.95,
        "resamples": 10000,
        "seed": 0,
    }
    assert c["verdict"] == stats.verdict(expected)
    assert c["mcnemar"] == {
        "metric": "hit_at_budget",
        "n": 3,
        "a_only": 1,
        "b_only": 1,
        "p_value": 1.0,
    }
    assert c["excluded"] == {"missing_a": 0, "missing_b": 0}
    assert c["stats_version"] == 1
    assert c["metric"] == {"name": "recall_at_budget", "params": {"budget": 500, "theta": 0.5}}
    assert [q["question_id"] for q in c["questions"]] == ["fa-002", "fa-004", "fa-001"]
    q2 = c["questions"][0]
    assert q2["diff"] == -0.5 and (q2["hit_a"], q2["hit_b"]) == (True, False)
    assert q2["question_type"] == "multi_passage"
    assert q2["trace_a"] == str(seeded.traces_a["fa-002"])
    assert c["a"]["config"]["name"] == "baseline" and c["b"]["config"]["name"] == "small"
    assert c["b"]["config"]["hash"] == seeded.cfg_b_hash
    assert c["a"]["build_id"] == str(seeded.build_id)


def test_comparison_other_metric_and_excluded(client: TestClient, seeded: Seed) -> None:
    r = client.get(f"/api/v1/comparisons?a={seeded.a}&b={seeded.c}&metric=budget_fill{Q}").json()
    assert r["n"] == 2 and r["excluded"] == {"missing_a": 0, "missing_b": 2}  # q3, q4 not done in C
    assert r["verdict"] == "no_detectable_difference" and r["ties"] == 2
    r2 = client.get(f"/api/v1/comparisons?a={seeded.a}&b={seeded.c}{Q}").json()
    assert r2["n"] == 2 and r2["excluded"] == {"missing_a": 0, "missing_b": 1}
    assert r2["mcnemar"]["p_value"] == 1.0 and r2["mcnemar"]["a_only"] == 0


def _set_sha(url: str, run: UUID, sha: str) -> None:
    with psycopg.connect(url) as conn:
        conn.execute(
            "UPDATE runs SET environment = environment"
            " || jsonb_build_object('golden_sha256', %s::text) WHERE id = %s",
            (sha, run),
        )
        conn.commit()


def test_comparison_refuses_different_golden_sha(
    migrated_db_url: str, client: TestClient, seeded: Seed
) -> None:
    url = f"/api/v1/comparisons?a={seeded.a}&b={seeded.b}{Q}"
    _set_sha(migrated_db_url, seeded.a, "a" * 64)
    assert client.get(url).status_code == 200  # legacy: b has no recorded sha
    _set_sha(migrated_db_url, seeded.b, "a" * 64)
    assert client.get(url).status_code == 200  # same sha
    _set_sha(migrated_db_url, seeded.b, "b" * 64)
    err(client.get(url), 409, "runs_not_comparable")


def test_comparison_errors(client: TestClient, seeded: Seed) -> None:
    base = "/api/v1/comparisons"
    err(client.get(f"{base}?a={seeded.a}&b={seeded.d}"), 409, "runs_not_comparable")
    err(client.get(f"{base}?a={seeded.a}&b={seeded.a}"), 422, "nothing_to_compare")
    err(client.get(f"{base}?a={seeded.a}&b={RAND}"), 404, "run_not_found")
    err(client.get(f"{base}?a={RAND}&b={seeded.a}"), 404, "run_not_found")
    err(client.get(f"{base}?a={seeded.a}&b={seeded.b}&metric=nope"), 422, "validation_error")
    err(client.get(f"{base}?a={seeded.a}&b={seeded.b}&budget=1"), 422, "validation_error")
    err(client.get(f"{base}?a={seeded.a}&b={seeded.b}&theta=0.1"), 422, "validation_error")
    err(client.get(f"{base}?a={seeded.a}"), 422, "validation_error")


def test_comparison_nothing_to_compare_when_no_values(client: TestClient, seeded: Seed) -> None:
    # run D has no done items, so there are no pairs (dataset version differs: use B vs D? no)
    with psycopg.connect(client.app.state.settings.database_url) as conn:  # type: ignore[attr-defined]
        conn.execute("UPDATE runs SET dataset_version = 'v1' WHERE id = %s", (seeded.d,))
        conn.commit()
    err(client.get(f"/api/v1/comparisons?a={seeded.a}&b={seeded.d}"), 422, "nothing_to_compare")


# ---------------------------------------------------------------- /traces


def test_trace_view_eval(client: TestClient, seeded: Seed) -> None:
    tid = seeded.traces_a["fa-001"]
    r = client.get(f"/api/v1/traces/{tid}")
    assert r.status_code == 200
    t = r.json()
    assert t["origin"] == "eval" and t["query"] == "fa-001" and t["rewritten_query"] is None
    assert t["links"] == {"run": {"run_id": str(seeded.a), "question_id": "fa-001"}, "chat": None}
    assert t["draft_id"] is None and t["llm_calls"] == []
    hits = {h["chunk"] for h in t["stages"]["vector"]["hits"]}
    assert len(hits) == 6 and set(t["chunks"]) == hits
    chunk = t["chunks"][t["stages"]["vector"]["hits"][0]["chunk"]]
    assert chunk["filename"] == "a.md" and chunk["preview"] == "alpha_0001"
    assert (chunk["start"], chunk["end"], chunk["token_count"]) == (0, 10, 300)
    assert chunk["heading_path"] == []


def test_trace_view_chat(client: TestClient, seeded: Seed) -> None:
    t = client.get(f"/api/v1/traces/{seeded.chat_trace}").json()
    assert t["origin"] == "chat" and t["rewritten_query"] == "what is a path?"
    assert t["links"]["run"] is None
    assert set(t["links"]["chat"]) == {"conversation_id", "message_id", "generation_id"}
    assert t["stages"]["mystery"] == {"x": 1}  # stored stages are passed through unmodified
    assert len(t["chunks"]) == 1
    assert t["llm_calls"] == [
        {
            "stage": "generate",
            "model": "m",
            "input_tokens": 10,
            "output_tokens": 5,
            "ms": 12.5,
            "cost_usd": 0.000123,
            "cache_hit": False,
        }
    ]


def test_trace_not_found(client: TestClient, seeded: Seed) -> None:
    err(client.get(f"/api/v1/traces/{RAND}"), 404, "trace_not_found")
    err(client.post(f"/api/v1/traces/{RAND}/promote"), 404, "trace_not_found")


def test_promote_idempotent(client: TestClient, seeded: Seed) -> None:
    url = f"/api/v1/traces/{seeded.chat_trace}/promote"
    first = client.post(url)
    assert first.status_code == 201, first.text
    d = first.json()
    assert d["question"] == "what is a path?" and d["original_query"] == "and that?"
    assert d["answer"] == "It is a path." and d["status"] == "draft"
    assert d["source_trace_id"] == str(seeded.chat_trace)
    second = client.post(url)
    assert second.status_code == 200 and second.json() == d
    assert client.get(f"/api/v1/traces/{seeded.chat_trace}").json()["draft_id"] == d["id"]


def test_promote_eval_trace_rejected(client: TestClient, seeded: Seed) -> None:
    r = client.post(f"/api/v1/traces/{seeded.traces_a['fa-001']}/promote")
    err(r, 422, "trace_not_promotable")


# ---------------------------------------------------------------- /pipeline-configs


def test_pipeline_configs(client: TestClient, seeded: Seed) -> None:
    items = client.get("/api/v1/pipeline-configs").json()["items"]
    names = [i["name"] for i in items]
    assert "baseline" in names and "small" in names
    assert set(items[0]) == {"id", "name", "config_hash", "body", "created_at"}
    assert [i["created_at"] for i in items] == sorted(
        (i["created_at"] for i in items), reverse=True
    )
    r = client.post("/api/v1/pipeline-configs", json={"name": "k10", "body": {"retrieval_k": 10}})
    assert r.status_code == 201, r.text
    again = client.post(
        "/api/v1/pipeline-configs", json={"name": "k10", "body": {"retrieval_k": 10}}
    )
    assert again.status_code == 200 and again.json()["id"] == r.json()["id"]
    assert r.json()["body"]["retrieval_k"] == 10
    assert client.get("/api/v1/pipeline-configs").json()["items"][0]["name"] == "k10"


def test_pipeline_configs_invalid(client: TestClient) -> None:
    err(
        client.post("/api/v1/pipeline-configs", json={"name": "x", "body": {"bogus": 1}}),
        422,
        "invalid_pipeline_config",
    )
    err(
        client.post("/api/v1/pipeline-configs", json={"name": "x", "body": {"retrieval_k": 0}}),
        422,
        "invalid_pipeline_config",
    )
    err(
        client.post("/api/v1/pipeline-configs", json={"name": " ", "body": {}}),
        422,
        "validation_error",
    )
    err(client.post("/api/v1/pipeline-configs", json={"name": "x"}), 422, "validation_error")
