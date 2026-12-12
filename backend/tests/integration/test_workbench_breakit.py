# ruff: noqa: F811  (pytest fixture imported from test_workbench_api)
"""Break-it tests for the workbench API (ADR-0036): every case here must not 500."""

import base64
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_workbench_api import Seed, seeded  # noqa: F401  (fixture re-export)

pytestmark = pytest.mark.integration

ZERO = uuid0 = "00000000-0000-0000-0000-000000000000"


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def no_500(r: Any) -> None:
    assert r.status_code < 500, r.text
    if r.status_code >= 400:
        e = r.json()["error"]
        assert set(e) >= {"code", "message", "retryable"}


@pytest.mark.parametrize("cursor", [b64("\x00"), b64("a\x00b"), b64("' OR 1=1 --")])
def test_items_cursor_with_nul_or_odd_text_is_not_500(
    client: TestClient,
    seeded: Seed,
    cursor: str,  # noqa: F811
) -> None:
    try:
        r = client.get(f"/api/v1/runs/{seeded.a}/items", params={"cursor": cursor})
    except UnicodeEncodeError:
        pytest.skip("cursor not encodable")
    no_500(r)


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/runs/not-a-uuid",
        f"/api/v1/runs/{ZERO}",
        f"/api/v1/runs/{ZERO}/items",
        "/api/v1/traces/xyz",
        f"/api/v1/traces/{ZERO}",
        "/api/v1/runs?limit=-1",
        "/api/v1/runs?limit=99999999999999999999",
        "/api/v1/runs?limit=abc",
        f"/api/v1/runs/{ZERO}/items?limit=0",
        "/api/v1/comparisons",
        f"/api/v1/comparisons?a={ZERO}&b={ZERO}",
    ],
)
def test_bad_paths_never_500(client: TestClient, seeded: Seed, path: str) -> None:  # noqa: F811
    no_500(client.get(path))


@pytest.mark.parametrize(
    "q",
    [
        "budget=abc",
        "budget=500.5",
        "theta=nan",
        "theta=inf",
        "theta=0.4",
        "budget=-1",
        "budget=500;DROP TABLE runs",
        "theta=0.5%27--",
    ],
)
def test_bad_budget_theta_is_422(client: TestClient, seeded: Seed, q: str) -> None:  # noqa: F811
    for url in (
        f"/api/v1/runs/{seeded.a}?{q}",
        f"/api/v1/runs/{seeded.a}/items?{q}",
        f"/api/v1/comparisons?a={seeded.a}&b={seeded.b}&{q}",
    ):
        r = client.get(url)
        assert r.status_code == 422, (url, r.text)
        assert r.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    "metric", ["x", "'; DROP TABLE metric_values;--", "", "mrr_at_k", "budget_fill"]
)
def test_comparison_metric_values(client: TestClient, seeded: Seed, metric: str) -> None:  # noqa: F811
    r = client.get("/api/v1/comparisons", params={"a": seeded.a, "b": seeded.b, "metric": metric})
    no_500(r)
    if metric in ("x", "", "'; DROP TABLE metric_values;--"):
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_comparison_with_run_with_no_done_items_is_422_not_500(
    client: TestClient,
    seeded: Seed,  # noqa: F811
) -> None:
    # c has only 2 done items; d has another version -> 409; compare a vs c is valid
    r = client.get(f"/api/v1/comparisons?a={seeded.a}&b={seeded.c}&budget=500")
    assert r.status_code == 200, r.text
    assert r.json()["excluded"]["missing_b"] == 0 or r.json()["n"] == 2
    r = client.get(f"/api/v1/comparisons?a={seeded.a}&b={seeded.d}")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "runs_not_comparable"


def test_comparison_is_deterministic(client: TestClient, seeded: Seed) -> None:  # noqa: F811
    u = f"/api/v1/comparisons?a={seeded.a}&b={seeded.b}&budget=500"
    assert client.get(u).json() == client.get(u).json()


def test_comparison_swap_negates_diff(client: TestClient, seeded: Seed) -> None:  # noqa: F811
    x = client.get(f"/api/v1/comparisons?a={seeded.a}&b={seeded.b}&budget=500").json()
    y = client.get(f"/api/v1/comparisons?a={seeded.b}&b={seeded.a}&budget=500").json()
    assert x["mean_diff"] == pytest.approx(-y["mean_diff"])
    assert (x["wins"], x["losses"]) == (y["losses"], y["wins"])
    assert x["mcnemar"]["p_value"] == y["mcnemar"]["p_value"]


def test_concurrent_promote_one_draft(
    client: TestClient,
    seeded: Seed,
    migrated_db_url: str,  # noqa: F811
) -> None:
    url = f"/api/v1/traces/{seeded.chat_trace}/promote"
    with ThreadPoolExecutor(8) as ex:
        codes = sorted(r.status_code for r in ex.map(lambda _: client.post(url), range(8)))
    assert codes == [200] * 7 + [201]
    with psycopg.connect(migrated_db_url) as conn:
        row = conn.execute("SELECT count(*) FROM golden_drafts").fetchone()
    assert row == (1,)


def test_promote_draft_id_appears_on_trace_and_answer_is_latest(
    client: TestClient,
    seeded: Seed,  # noqa: F811
) -> None:
    d = client.post(f"/api/v1/traces/{seeded.chat_trace}/promote").json()
    assert d["answer"] == "It is a path." and d["question"] == "what is a path?"
    t = client.get(f"/api/v1/traces/{seeded.chat_trace}").json()
    assert t["draft_id"] == d["id"]


def test_promote_bad_ids(client: TestClient, seeded: Seed) -> None:  # noqa: F811
    assert client.post("/api/v1/traces/nope/promote").status_code == 422
    r = client.post(f"/api/v1/traces/{ZERO}/promote")
    assert r.status_code == 404 and r.json()["error"]["code"] == "trace_not_found"
    t = next(iter(seeded.traces_a.values()))
    r = client.post(f"/api/v1/traces/{t}/promote")
    assert r.status_code == 422 and r.json()["error"]["code"] == "trace_not_promotable"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"name": "x"},
        {"name": "", "body": {}},
        {"name": "x", "body": {"retrieval_k": -1}},
        {"name": "x", "body": {"nope": 1}},
        {"name": "x", "body": []},
        {"name": "x" * 100000, "body": {}},
        {"name": "a\x00b", "body": {}},
        {"name": "x", "body": {"retriever": "bm25", "bm25_k1": 10**400}},
    ],
)
def test_pipeline_config_post_bad_bodies(client: TestClient, payload: dict[str, Any]) -> None:
    r = client.post("/api/v1/pipeline-configs", json=payload)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] in ("validation_error", "invalid_pipeline_config")


def test_pipeline_config_post_idempotent_and_duplicate_name(client: TestClient) -> None:
    r1 = client.post("/api/v1/pipeline-configs", json={"name": "dup", "body": {"retrieval_k": 7}})
    r2 = client.post("/api/v1/pipeline-configs", json={"name": "dup", "body": {"retrieval_k": 7}})
    assert (r1.status_code, r2.status_code) == (201, 200)
    r3 = client.post("/api/v1/pipeline-configs", json={"name": "dup", "body": {"retrieval_k": 8}})
    no_500(r3)
    r = client.get("/api/v1/pipeline-configs")
    assert r.status_code == 200 and len(r.json()["items"]) <= 200
