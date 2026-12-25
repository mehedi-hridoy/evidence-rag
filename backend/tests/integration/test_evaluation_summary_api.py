"""GET /evaluation/summary (ADR-0057) over the seeded workbench world."""

import json
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from run_fixtures import run_async, write_golden
from test_workbench_api import Seed, golden_rows, seed

from evidencerag.adapters.golden import load_golden
from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.core.judges import CORRECTNESS_METRIC, CORRECTNESS_RUBRIC_VERSION
from evidencerag.services import evaluation_summary
from evidencerag.services.answer_report import ANSWER_PARAMS_HASH
from evidencerag.services.judges import JUDGE_METRIC_VERSION

pytestmark = pytest.mark.integration
URL = "/api/v1/evaluation/summary"


@pytest.fixture
def seeded(
    migrated_db_url: str, tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Seed:
    golden = load_golden(write_golden(tmp_path, golden_rows()))
    s = run_async(migrated_db_url, lambda pool: seed(pool, golden))
    with psycopg.connect(migrated_db_url) as conn:  # run b becomes a different kind of setup
        conn.execute(
            "UPDATE runs SET status = 'completed', finished_at = now() WHERE id = %s", (s.b,)
        )
        conn.execute(
            "INSERT INTO pipeline_configs (name, config_hash, body) VALUES ('bm25', 'hb', %s)",
            (json.dumps({"retriever": "bm25"}),),
        )
        conn.execute("UPDATE runs SET config_hash = 'hb' WHERE id = %s", (s.b,))
        row = conn.execute("SELECT chunker_config ->> 'name' FROM index_builds").fetchone()
        assert row is not None
    monkeypatch.setattr(evaluation_summary, "BASELINE", ("vector", False, row[0] or "unknown"))
    return s


def test_empty_database_gives_an_empty_summary(client: TestClient) -> None:
    assert client.get(URL).json() == {"budget": 1000, "theta": 0.5, "test_sets": []}


def test_unknown_budget_is_refused(client: TestClient) -> None:
    assert client.get(URL, params={"budget": 7}).status_code == 422


def test_one_bar_per_setup_compared_with_plain_vector_search(
    client: TestClient, seeded: Seed
) -> None:
    [ts] = client.get(URL, params={"budget": 500}).json()["test_sets"]
    assert ts["answers"] is None
    by = {s["retriever"]: s for s in ts["setups"]}
    # Only completed runs: c (unfinished) and d (nothing done) are not shown.
    assert {k: UUID(v["run_id"]) for k, v in by.items()} == {"vector": seeded.a, "bm25": seeded.b}
    assert by["vector"]["baseline"] and by["vector"]["versus"] is None
    assert by["vector"]["mean"] == pytest.approx(0.5)
    versus = by["bm25"]["versus"]
    assert versus["mean_diff"] == pytest.approx(1 / 6)
    assert versus["verdict"] == "unclear" and versus["low"] < 0 < versus["high"]
    assert [s["mean"] for s in ts["setups"]] == sorted(
        (s["mean"] for s in ts["setups"]), reverse=True
    )


def test_answers_are_counted_once_graded(
    client: TestClient, seeded: Seed, migrated_db_url: str
) -> None:
    with psycopg.connect(migrated_db_url) as conn:
        conn.execute("UPDATE runs SET mode = 'answer' WHERE id = %s", (seeded.a,))
    [ts] = client.get(URL, params={"budget": 500}).json()["test_sets"]
    assert ts["answers"]["run_id"] == str(seeded.a)
    assert ts["answers"]["counts"] is None and ts["answers"]["times"] is None

    params = json.dumps({"judge_model": "judge", "rubric_version": CORRECTNESS_RUBRIC_VERSION})
    with psycopg.connect(migrated_db_url) as conn:
        for qid, tid in seeded.traces_a.items():
            insert = (
                "INSERT INTO metric_values (trace_id, metric, metric_version, params_hash, params,"
                " value) VALUES (%s, %s, %s, %s, %s, %s)"
            )
            refused = 1.0 if qid == "fa-003" else 0.0  # the unanswerable question
            conn.execute(
                insert,
                (tid, am.ABSTAINED, am.ANSWER_METRIC_VERSION, ANSWER_PARAMS_HASH, "{}", refused),
            )
            grade = {"fa-001": 1.0, "fa-002": 0.5, "fa-003": 1.0, "fa-004": 0.0}[qid]
            conn.execute(
                insert, (tid, CORRECTNESS_METRIC, JUDGE_METRIC_VERSION, "p", params, grade)
            )
    [ts] = client.get(URL, params={"budget": 500}).json()["test_sets"]
    counts = ts["answers"]["counts"]
    assert {k: counts[k] for k in ("answerable", "right", "partly", "wrong", "refused")} == {
        "answerable": 3, "right": 1, "partly": 1, "wrong": 1, "refused": 0,
    }  # fmt: skip
    assert (counts["unanswerable"], counts["correctly_refused"]) == (1, 1)
    assert counts["judge_model"] == "judge"


def test_repeat_runs_and_runs_without_metrics_do_not_replace_a_full_run(
    client: TestClient, seeded: Seed, migrated_db_url: str
) -> None:
    with psycopg.connect(migrated_db_url) as conn:
        # d is newer than a, of the same kind, on the same test set, and has no metrics.
        conn.execute(
            "UPDATE runs SET status = 'completed', finished_at = now(), dataset_version = 'v1'"
            " WHERE id = %s",
            (seeded.d,),
        )
    [ts] = client.get(URL, params={"budget": 500}).json()["test_sets"]
    assert {s["run_id"] for s in ts["setups"]} == {str(seeded.a), str(seeded.b)}
    with psycopg.connect(migrated_db_url) as conn:
        conn.execute(
            'UPDATE runs SET environment = environment || \'{"variance": {"tag": "t"}}\''
            " WHERE id = %s",
            (seeded.b,),
        )
    [ts] = client.get(URL, params={"budget": 500}).json()["test_sets"]
    assert {s["run_id"] for s in ts["setups"]} == {str(seeded.a)}
