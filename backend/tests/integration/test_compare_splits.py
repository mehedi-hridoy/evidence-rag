"""#160: language/register splits in run compare.

Golden: 12 en/en standard questions (cmp-01..12) and 2 bn/bn standard questions (cmp-13, 14).
Run A recall = 0.0 everywhere, run B = 1.0 everywhere, hit = 0.25 (>0) in both.
en-en cell: n 12 >= MIN_CELL_N -> compared: mean_a 0, mean_b 1, diff 1, 12 wins, interval [1, 1]
  -> b_better; McNemar over 12 pairs, no discordant pair, p = 1.
bn-bn: n 2 -> skipped (too_few_questions); en-bn, bn-en: n 0 -> skipped. Register standard: 14
  questions -> ok; colloquial/dialect: n 0 skipped. Query language en: 12 ok, bn: 2 skipped.
"""

from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from run_fixtures import golden_b_rows, question, run_async, write_golden
from test_language_strata import _seed_run  # noqa: PLC2701

from evidencerag.adapters.golden import load_golden
from evidencerag.services.compare import MIN_CELL_N
from evidencerag.services.run_reports import metric_ref

pytestmark = pytest.mark.integration


def rows() -> list[dict[str, Any]]:
    en = [
        question(f"cmp-{i:02d}", "q", "direct", language="en", register="standard")
        for i in range(1, 13)
    ]
    bn = [
        question(f"cmp-{i}", "q", "direct", [("a.md", "কখগ")], language="bn", register="standard")
        for i in (13, 14)
    ]
    return [*en, *bn]


def two_runs(url: str, path: Path) -> tuple[UUID, UUID]:
    g = load_golden(path)
    qids = [q.id for q in g.questions]
    hit = metric_ref(
        "hit_at_budget", budget=500, theta=0.5, dataset=g.dataset, dataset_version=g.version
    )
    a = run_async(url, lambda p: _seed_run(p, path, values=dict.fromkeys(qids, 0.0), extra=hit))
    b = run_async(url, lambda p: _seed_run(p, path, values=dict.fromkeys(qids, 1.0), extra=hit))
    return a, b


def compare(client: TestClient, a: UUID, b: UUID) -> dict[str, Any]:
    r = client.get(f"/api/v1/comparisons?a={a}&b={b}&budget=500&theta=0.5")
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def test_cells_compared_or_skipped(
    migrated_db_url: str, client: TestClient, tmp_path: Path
) -> None:
    a, b = two_runs(migrated_db_url, write_golden(tmp_path, rows(), dataset="cmp"))
    s = compare(client, a, b)["splits"]
    assert s["min_n"] == MIN_CELL_N == 10
    assert s["document_language_basis"] == "evidence"
    pairs = {(c["query_language"], c["document_language"]): c for c in s["by_language_pair"]}
    assert list(pairs) == [("en", "en"), ("en", "bn"), ("bn", "en"), ("bn", "bn")]
    ok = pairs[("en", "en")]
    assert (ok["n"], ok["status"], ok["reason"]) == (12, "ok", None)
    c = ok["comparison"]
    assert (ok["mean_a"], ok["mean_b"], c["mean_diff"]) == (0.0, 1.0, 1.0)
    assert s["inference"] == "exploratory" and s["strata_mismatch"] == 0
    assert (c["wins"], c["losses"], c["ties"]) == (12, 0, 0)
    assert (c["interval"]["low"], c["interval"]["high"]) == (1.0, 1.0)
    assert c["verdict"] == "b_better"
    assert c["mcnemar"] == {
        "metric": "hit_at_budget",
        "n": 12,
        "a_only": 0,
        "b_only": 0,
        "p_value": 1.0,
    }
    for key, n in ((("bn", "bn"), 2), (("en", "bn"), 0), (("bn", "en"), 0)):
        cell = pairs[key]
        assert (cell["n"], cell["status"], cell["reason"], cell["comparison"]) == (
            n,
            "skipped",
            "too_few_questions",
            None,
        )
        # skipped cells still show both means (null when empty)
        assert (cell["mean_a"], cell["mean_b"]) == ((0.0, 1.0) if n else (None, None))
    regs = {c["register"]: c for c in s["by_register"]}
    assert list(regs) == ["standard", "colloquial", "dialect"]
    assert (regs["standard"]["n"], regs["standard"]["status"]) == (14, "ok")
    assert regs["dialect"]["status"] == "skipped" and regs["dialect"]["n"] == 0
    langs = {c["language"]: c for c in s["by_query_language"]}
    assert list(langs) == ["en", "bn"]
    assert (langs["en"]["n"], langs["en"]["status"]) == (12, "ok")
    assert (langs["bn"]["n"], langs["bn"]["status"]) == (2, "skipped")


def test_splits_null_for_v1_and_for_one_run_without_strata(
    migrated_db_url: str, client: TestClient, tmp_path: Path
) -> None:
    v1 = write_golden(tmp_path / "v1", [question(f"x{i}", "q") for i in range(3)], dataset="v1")
    a, b = two_runs(migrated_db_url, v1)
    assert compare(client, a, b)["splits"] is None

    a, b = two_runs(migrated_db_url, write_golden(tmp_path / "b", golden_b_rows(), dataset="gb"))
    assert compare(client, a, b)["splits"] is not None
    with psycopg.connect(migrated_db_url) as conn:
        conn.execute(
            "UPDATE run_items SET question_language = NULL, question_register = NULL"
            " WHERE run_id = %s",
            (b,),
        )
        conn.commit()
    assert compare(client, a, b)["splits"] is None


def test_register_key_in_openapi(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"]["RegisterCompareCellOut"]
    assert "register" in schema["properties"]
