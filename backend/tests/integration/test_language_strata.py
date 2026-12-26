"""#152: documents.language, backfill, run_items strata and the splits in the run detail.

Golden B (run_fixtures): 8 questions, all done, recall_at_budget (budget 500, theta .5) seeded:
  gb-1 en/en 1.0 | gb-2 en/bn 0.0 | gb-3 bn/en 0.5 | gb-4 bn/bn 1.0 | gb-5 bn/bn colloquial 0.0
  gb-6 bn/bn dialect 0.5 | gb-7 bn unanswerable None | gb-8 en/other 1.0
Pairs: en-en 1.0 (n 1), en-bn 0.0, bn-en 0.5, bn-bn (1.0 + 0.0 + 0.5) / 3 = 0.5 (n 3 questions),
  en-other 1.0 appended; gb-7 has no evidence language and is left out of the pair table.
Register: standard (gb-1,2,3,4,7,8) values 1, 0, .5, 1, 1 -> 3.5 / 5 = 0.7 (n 5 of 6 questions);
  colloquial 0.0; dialect 0.5.
Query language: en (gb-1,2,8) (1 + 0 + 1) / 3; bn (gb-3,4,5,6,7) (.5 + 1 + 0 + .5) / 4 = 0.5,
  n 4 of 5 questions.
"""

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from run_fixtures import GOLDEN_B_DOCS, golden_b_rows, make_world, question, run_async, write_golden

from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.backfills import backfill_document_languages
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import retrieval_metrics as rm
from evidencerag.domain.ids import IndexBuildId
from evidencerag.domain.trace import ContextStage, Hit, Trace, VectorStage
from evidencerag.services import run_reports
from evidencerag.services.run_reports import MetricRef, metric_ref

pytestmark = pytest.mark.integration

URL = "/api/v1/runs/{}?budget=500&theta=0.5"
RECALL = {
    "gb-1": 1.0,
    "gb-2": 0.0,
    "gb-3": 0.5,
    "gb-4": 1.0,
    "gb-5": 0.0,
    "gb-6": 0.5,
    "gb-7": None,
    "gb-8": 1.0,
}


def _trace(world: Any, qid: str) -> Trace:
    return Trace(
        origin="eval",
        build_id=IndexBuildId(world.build_id),
        config_hash="h",
        query=qid,
        vector=VectorStage(hits=(Hit(chunk=world.chunk["a0"], rank=1, score=1.0),), ms=1.0),
        context=ContextStage(chunks=(), history_turns=0, dropped_turns=0, tokens=0),
    )


async def _seed_run(
    pool: Pool,
    golden_path: Path,
    *,
    values: dict[str, float | None],
    extra: MetricRef | None = None,
) -> UUID:
    golden = load_golden(golden_path)
    world = await make_world(pool)
    ref = metric_ref(
        "recall_at_budget",
        budget=500,
        theta=0.5,
        dataset=golden.dataset,
        dataset_version=golden.version,
    )
    async with pool.connection() as conn:
        rid = await repo.create_run(
            conn,
            build_id=IndexBuildId(world.build_id),
            config_hash="h",
            dataset=golden.dataset,
            dataset_version=golden.version,
            split="dev",
            git_commit="c",
            environment={},
            questions=list(golden.questions),
        )
        for q in golden.questions:
            tid = await repo.complete_item(conn, rid, q.id, _trace(world, q.id))
            for r, v in ((ref, values.get(q.id)), (extra, 0.25)):
                if r is None:
                    continue
                await conn.execute(
                    "INSERT INTO metric_values (trace_id, metric, metric_version, params_hash,"
                    " params, value) VALUES (%s, %s, %s, %s, %s::jsonb, %s)",
                    (tid, r.name, rm.METRIC_VERSION, r.key[1], json.dumps(r.params), v),
                )
    return UUID(str(rid))


def _run(url: str, golden_path: Path, **kw: Any) -> UUID:
    return run_async(url, lambda pool: _seed_run(pool, golden_path, **kw))


def _splits(client: TestClient, rid: UUID) -> Any:
    r = client.get(URL.format(rid))
    assert r.status_code == 200, r.text
    return r.json()["splits"]


def _recall(cell: dict[str, Any]) -> dict[str, Any]:
    return {m["name"]: m for m in cell["metrics"]}["recall_at_budget"]


def test_golden_b_run_items_columns_and_splits(
    migrated_db_url: str, client: TestClient, tmp_path: Path
) -> None:
    path = write_golden(tmp_path, golden_b_rows())
    rid = _run(migrated_db_url, path, values=RECALL)
    with psycopg.connect(migrated_db_url) as conn:
        rows = conn.execute(
            "SELECT question_id, question_language, question_register, evidence_language"
            " FROM run_items WHERE run_id = %s ORDER BY question_id",
            (rid,),
        ).fetchall()
    assert rows == [
        ("gb-1", "en", "standard", "en"),
        ("gb-2", "en", "standard", "bn"),
        ("gb-3", "bn", "standard", "en"),
        ("gb-4", "bn", "standard", "bn"),
        ("gb-5", "bn", "colloquial", "bn"),
        ("gb-6", "bn", "dialect", "bn"),
        ("gb-7", "bn", "standard", None),
        ("gb-8", "en", "standard", "other"),
    ]
    s = _splits(client, rid)
    assert s["document_language_basis"] == "evidence"
    pairs = {(c["query_language"], c["document_language"]): c for c in s["by_language_pair"]}
    assert list(pairs) == [
        ("en", "en"),
        ("en", "bn"),
        ("bn", "en"),
        ("bn", "bn"),
        ("en", "other"),
    ]
    got = {k: (c["n_questions"], _recall(c)["mean"], _recall(c)["n"]) for k, c in pairs.items()}
    assert got == {
        ("en", "en"): (1, 1.0, 1),
        ("en", "bn"): (1, 0.0, 1),
        ("bn", "en"): (1, 0.5, 1),
        ("bn", "bn"): (3, 0.5, 3),
        ("en", "other"): (1, 1.0, 1),
    }
    regs = {c["register"]: c for c in s["by_register"]}
    assert list(regs) == ["standard", "colloquial", "dialect"]
    assert (regs["standard"]["n_questions"], _recall(regs["standard"])["n"]) == (6, 5)
    assert _recall(regs["standard"])["mean"] == pytest.approx(0.7)
    assert _recall(regs["colloquial"])["mean"] == 0.0
    assert _recall(regs["dialect"])["mean"] == 0.5
    langs = {c["language"]: c for c in s["by_query_language"]}
    assert list(langs) == ["en", "bn"]
    assert _recall(langs["en"])["mean"] == pytest.approx(2 / 3)
    assert (langs["bn"]["n_questions"], _recall(langs["bn"])["n"]) == (5, 4)
    assert _recall(langs["bn"])["mean"] == 0.5
    assert [m["name"] for m in langs["bn"]["metrics"]] == [
        "recall_at_budget",
        "hit_at_budget",
        "mrr_at_k",
        "budget_fill",
    ]


def test_empty_cells_are_listed(migrated_db_url: str, client: TestClient, tmp_path: Path) -> None:
    rows = [r for r in golden_b_rows() if r["id"] in ("gb-1", "gb-4")]
    rid = _run(migrated_db_url, write_golden(tmp_path, rows), values=RECALL)
    s = _splits(client, rid)
    pairs = {(c["query_language"], c["document_language"]): c for c in s["by_language_pair"]}
    assert list(pairs) == [("en", "en"), ("en", "bn"), ("bn", "en"), ("bn", "bn")]
    empty = pairs[("en", "bn")]
    assert empty["n_questions"] == 0
    assert all(m["mean"] is None and m["n"] == 0 for m in empty["metrics"])
    assert [c["register"] for c in s["by_register"]] == ["standard", "colloquial", "dialect"]
    assert s["by_register"][2]["n_questions"] == 0


def test_v1_run_and_old_run_have_null_splits(
    migrated_db_url: str, client: TestClient, tmp_path: Path
) -> None:
    v1 = write_golden(tmp_path / "v1", [question("fa-001", "q one")])
    rid = _run(migrated_db_url, v1, values={"fa-001": 1.0})
    with psycopg.connect(migrated_db_url) as conn:
        cols = conn.execute(
            "SELECT question_language, question_register, evidence_language FROM run_items"
            " WHERE run_id = %s",
            (rid,),
        ).fetchall()
    assert cols == [(None, None, "en")]  # evidence language is derived even for v1 files
    assert _splits(client, rid) is None

    b = write_golden(tmp_path / "b", golden_b_rows(), dataset="gb")
    old = _run(migrated_db_url, b, values=RECALL)
    assert _splits(client, old) is not None
    with psycopg.connect(migrated_db_url) as conn:
        conn.execute(
            "UPDATE run_items SET question_language = NULL, question_register = NULL"
            " WHERE run_id = %s",
            (old,),
        )
        conn.commit()
    assert _splits(client, old) is None


def test_answer_refs_appear_in_by_query_language_only(
    migrated_db_url: str, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = MetricRef("fake_answer", {"p": 1}, ("fake_answer", "ph"))
    monkeypatch.setattr(run_reports, "answer_refs", lambda row: [fake])
    path = write_golden(tmp_path, golden_b_rows())
    rid = _run(migrated_db_url, path, values=RECALL, extra=fake)
    s = _splits(client, rid)
    langs = {c["language"]: c for c in s["by_query_language"]}
    fa = {m["name"]: m for m in langs["bn"]["metrics"]}["fake_answer"]
    assert (fa["mean"], fa["n"], fa["params"]) == (0.25, 5, {"p": 1})
    for table in ("by_language_pair", "by_register"):
        assert all("fake_answer" not in {m["name"] for m in c["metrics"]} for c in s[table])


def test_answer_refs_is_empty_on_dev() -> None:
    assert run_reports.answer_refs(None) == []  # type: ignore[arg-type]


def test_check_constraints(migrated_db_url: str) -> None:
    with psycopg.connect(migrated_db_url) as conn:
        coll = conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id").fetchone()
        assert coll is not None
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO documents (collection_id, filename, content_hash, parser_version,"
                " text, sections, language) VALUES (%s, 'f', 'h', 'p', 't', '[]'::jsonb, 'fr')",
                (coll[0],),
            )


def test_backfill_sets_languages_and_is_idempotent(migrated_db_url: str) -> None:
    texts = {"en.md": GOLDEN_B_DOCS["en.md"], "bn.md": GOLDEN_B_DOCS["bn.md"], "n.md": "2024 15"}
    with psycopg.connect(migrated_db_url) as conn:
        coll = conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id").fetchone()
        assert coll is not None
        for name, text in texts.items():
            conn.execute(
                "INSERT INTO documents (collection_id, filename, content_hash, parser_version,"
                " text, sections) VALUES (%s, %s, %s, 'p', %s,"
                ' \'[{"heading_path": [], "start": 0, "end": 1}]\'::jsonb)',
                (coll[0], name, name, text),
            )
        conn.commit()
        assert conn.execute("SELECT count(*) FROM documents WHERE language IS NULL").fetchone() == (
            3,
        )
    assert backfill_document_languages(migrated_db_url, batch=2) == 3  # two batches
    with psycopg.connect(migrated_db_url) as conn:
        got = dict(conn.execute("SELECT filename, language FROM documents").fetchall())  # type: ignore[arg-type]
    assert got == {"en.md": "en", "bn.md": "bn", "n.md": "other"}
    assert backfill_document_languages(migrated_db_url) == 0


def test_ingest_writes_language_and_list_returns_it(client: TestClient) -> None:
    cid = client.post("/api/v1/collections", json={"name": "c"}).json()["id"]
    files = [("files", (n, t.encode(), "text/markdown")) for n, t in GOLDEN_B_DOCS.items()]
    r = client.post(f"/api/v1/collections/{cid}/documents", files=files)
    assert r.status_code in (200, 201), r.text
    docs = client.get(f"/api/v1/collections/{cid}/documents").json()["items"]
    assert {d["filename"]: d["language"] for d in docs} == {
        "en.md": "en",
        "bn.md": "bn",
        "mixed.md": "en",  # 11 Bangla letters among ~60 Latin: under 30%
    }


def test_register_key_is_not_renamed_in_json_or_openapi(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"]["RegisterCellOut"]
    assert set(schema["properties"]) == {"register", "n_questions", "metrics"}
