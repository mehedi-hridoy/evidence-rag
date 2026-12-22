"""#139: answer metrics per trace, idempotent backfill, run report, API and compare."""

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from run_fixtures import golden_b_rows, make_world, question, run_async, write_golden
from test_answer_runs import COMMIT, execute, make_engine, start

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation import answer_metrics as am
from evidencerag.core.evaluation.split import Split
from evidencerag.core.llm import Delta, Message
from evidencerag.domain.answer import ABSTAIN_PHRASE
from evidencerag.domain.ids import IndexBuildId
from evidencerag.domain.trace import ContextStage, Trace, VectorStage
from evidencerag.interfaces.api.schemas import RunDetailOut
from evidencerag.services import metrics, runs
from evidencerag.services.answer_report import ANSWER_PARAMS_HASH

pytestmark = pytest.mark.integration

MARK = "ZZABSTAIN"  # a question containing this makes the fake LLM abstain


class MarkerLLM(FakeLLMClient):
    """Abstains (the fixed phrase) for questions carrying ``MARK``; otherwise the fake answer."""

    async def stream(self, messages: list[Message], model: str, **kw: Any) -> AsyncGenerator[Delta]:
        self._answer = ABSTAIN_PHRASE if any(MARK in m.content for m in messages) else None
        async for d in super().stream(messages, model, **kw):
            yield d


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    rows = [
        question("fa-001", "how does thing 1 work?"),
        question("fa-002", f"{MARK} how does thing 2 work?"),  # answerable, abstains: fp
        question("fa-003", "how does thing 3 work?"),
        question("fa-004", "how does thing 4 work?"),
        question("fa-900", f"{MARK} airspeed of a swallow?", "unanswerable"),  # tp
        question("fa-901", "what is the moon made of?", "unanswerable"),  # answered: fn
        question("fa-902", "who won the cup?", "unanswerable"),  # answered: fn
    ]
    return load_golden(write_golden(tmp_path, rows))


def dev_questions(golden: GoldenSet) -> list[Any]:
    return list(golden.split(Split.DEV))


def expected_rows(golden: GoldenSet) -> list[tuple[bool, bool]]:
    return [(q.answerable, MARK in q.text) for q in dev_questions(golden)]


async def answer_run(pool: Pool, golden: GoldenSet, build_id: UUID, inner: FakeLLMClient) -> UUID:
    deps = make_engine(pool, inner)
    rid = await start(pool, build_id, golden, deps)
    out = await execute(pool, rid, golden, deps)
    assert out.failed == 0
    return rid


async def answer_values(pool: Pool, run_id: UUID) -> dict[str, dict[str, float | None]]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT ri.question_id, mv.metric, mv.value FROM run_items ri"
            " JOIN metric_values mv ON mv.trace_id = ri.trace_id"
            " WHERE ri.run_id = %s AND mv.metric = ANY(%s) AND mv.metric_version = %s",
            (run_id, list(am.ANSWER_METRICS), am.ANSWER_METRIC_VERSION),
        )
        out: dict[str, dict[str, float | None]] = {}
        for q, m, v in await cur.fetchall():
            out.setdefault(q, {})[m] = v
        return out


def test_per_trace_values_and_idempotent_backfill(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await answer_run(pool, golden, world.build_id, MarkerLLM())
        first = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert first.written > 0
        values = await answer_values(pool, rid)
        qs = dev_questions(golden)
        assert set(values) == {q.id for q in qs}
        for q in qs:
            v = values[q.id]
            assert set(v) == set(am.ANSWER_METRICS)
            assert v["abstained"] == float(MARK in q.text)
            assert v["verify_parse_error"] == 0.0
            if MARK in q.text:  # the abstain phrase makes no claim and cites nothing
                assert v["claims_total"] == 0.0 and v["citations"] == 0.0
            else:
                assert (v["claims_total"] or 0) > 0 and (v["citations"] or 0) > 0
                parts = [v[f"claims_{x}"] for x in ("supported", "misattributed", "unsupported")]
                assert sum(p or 0 for p in parts) + (v["claims_uncited"] or 0) == v["claims_total"]
        again = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert again.written == 0 and again.existing == first.written + first.existing

        # a lost answer-metric set is filled in again by the backfill, nothing else changes
        async with pool.connection() as conn:
            await conn.execute(
                "DELETE FROM metric_values WHERE metric = ANY(%s)", (list(am.ANSWER_METRICS),)
            )
        assert await answer_values(pool, rid) == {}
        outcomes, unmatched = await metrics.backfill_metrics(pool, golden_sets=[golden])
        assert unmatched == []
        assert sum(o.written for o in outcomes) == len(qs) * len(am.ANSWER_METRICS)
        assert await answer_values(pool, rid) == values

    run_async(migrated_db_url, scenario)


def test_retrieval_run_gets_no_answer_values(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await runs.start_run(
            pool,
            build_id=world.build_id,
            config_body={"retrieval_k": 4, "budget_tokens": 3},
            golden=golden,
            split=Split.DEV,
            git_commit=COMMIT,
        )
        await runs.execute_run(
            pool,
            run_id=rid,
            config_body={"retrieval_k": 4, "budget_tokens": 3},
            golden=golden,
            embedder=FakeEmbedder(),
            git_commit=COMMIT,
        )
        await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert await answer_values(pool, rid) == {}

    run_async(migrated_db_url, scenario)


def test_report_api_and_compare(
    client: TestClient, migrated_db_url: str, golden: GoldenSet
) -> None:
    ids: dict[str, UUID] = {}

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        ids["a"] = await answer_run(pool, golden, world.build_id, MarkerLLM())
        ids["b"] = await answer_run(pool, golden, world.build_id, MarkerLLM())
        body = {"retrieval_k": 3, "budget_tokens": 3}
        ids["r"] = await runs.start_run(
            pool,
            build_id=world.build_id,
            config_body=body,
            golden=golden,
            split=Split.DEV,
            git_commit=COMMIT,
        )
        await runs.execute_run(
            pool,
            run_id=ids["r"],
            config_body=body,
            golden=golden,
            embedder=FakeEmbedder(),
            git_commit=COMMIT,
        )
        for rid in ids.values():
            await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        # Make run b worse on every question: one more unsupported claim each.
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE metric_values SET value = value + 1 WHERE metric = 'claims_unsupported'"
                " AND value IS NOT NULL AND trace_id IN"
                " (SELECT trace_id FROM run_items WHERE run_id = %s)",
                (ids["b"],),
            )

    run_async(migrated_db_url, scenario)
    rows = expected_rows(golden)
    pr = am.abstention_pr(rows)

    d = client.get(f"/api/v1/runs/{ids['a']}").json()
    assert d["mode"] == "answer"
    ans = d["answer"]
    assert ans["metric_version"] == 1 and ans["n_items"] == len(rows)
    assert ans["splits"] is None  # v1 golden: no strata
    ab = ans["abstention"]
    assert (ab["tp"], ab["fp"], ab["fn"], ab["n_unanswerable"], ab["n_answerable"]) == (
        pr.tp,
        pr.fp,
        pr.fn,
        pr.n_unanswerable,
        pr.n_answerable,
    )
    assert ab["precision"] == pr.precision and ab["recall"] == pr.recall
    v = ans["verdicts"]
    assert v["claims_total"] == sum(
        v[k] for k in ("supported", "misattributed", "unsupported", "uncited")
    )
    assert v["claims_total"] > 0
    assert sum(x for x in v["micro"].values() if x is not None) == pytest.approx(1.0)
    assert 0.0 <= v["macro_supported_share"]["mean"] <= 1.0
    assert ans["verify_parse_error"] == {"rate": 0.0, "n": len(rows)}  # all were verified
    assert ans["length_count"] == 0
    assert ans["citations"]["unresolved"] == 0 and ans["citations"]["total"] > 0

    r = client.get(f"/api/v1/runs/{ids['r']}").json()
    assert r["mode"] == "retrieval" and r["answer"] is None
    listed = {i["id"]: i["mode"] for i in client.get("/api/v1/runs").json()["items"]}
    assert listed == {str(ids["a"]): "answer", str(ids["b"]): "answer", str(ids["r"]): "retrieval"}

    ok = client.get(
        "/api/v1/comparisons", params={"a": ids["a"], "b": ids["b"], "metric": "claims_supported"}
    )
    assert ok.status_code == 200, ok.text
    cmp = ok.json()
    assert cmp["n"] > 0 and cmp["mean_diff"] == 0.0 and cmp["mean_a"] == cmp["mean_b"]
    assert cmp["metric"]["name"] == "claims_supported" and cmp["higher_is_better"] is True
    assert cmp["mcnemar"] is None  # a count, not a binary metric

    # Lower is better: B has more unsupported claims, so A is better and the diff is negative.
    low = client.get(
        "/api/v1/comparisons", params={"a": ids["a"], "b": ids["b"], "metric": "claims_unsupported"}
    ).json()
    assert low["higher_is_better"] is False
    assert low["verdict"] == "a_better"
    assert low["mean_b"] == pytest.approx(low["mean_a"] + 1) and low["mean_diff"] < 0
    assert low["wins"] == 0 and low["losses"] == low["n"]
    assert all(q["diff"] == -1.0 for q in low["questions"])

    # Metrics with no direction are refused.
    for name in ("abstained", "claims_total", "citations"):
        refused = client.get(
            "/api/v1/comparisons", params={"a": ids["a"], "b": ids["b"], "metric": name}
        )
        assert refused.status_code == 422, refused.text

    for a, b in ((ids["a"], ids["r"]), (ids["r"], ids["a"])):
        bad = client.get("/api/v1/comparisons", params={"a": a, "b": b, "metric": "claims_total"})
        assert bad.status_code == 409, bad.text
        assert bad.json()["error"]["code"] == "runs_not_comparable"
    # retrieval metrics still compare an answer run with a retrieval run
    assert (
        client.get(
            "/api/v1/comparisons", params={"a": ids["a"], "b": ids["r"], "metric": "mrr_at_k"}
        ).status_code
        == 200
    )


def test_answer_splits_in_run_detail(
    client: TestClient, migrated_db_url: str, tmp_path: Path
) -> None:
    # Golden B: en = gb-1, 2, 8; bn = gb-3..7 (gb-7 unanswerable, gb-5 colloquial, gb-6 dialect).
    # bn: gb-4 (answerable) and gb-7 abstain -> P 1/2, R 1/1; gb-3 is a parse error -> 1/5;
    #     claims: gb-5 1 of 2 supported, gb-6 2 of 2 -> micro 3/4.
    # en: nothing abstains, nothing unanswerable -> P, R null; 3 of 6 claims supported.
    golden = load_golden(write_golden(tmp_path, golden_b_rows()))
    claims = {"gb-3": None, "gb-4": (0, 0), "gb-6": (2, 2), "gb-7": (0, 0)}

    async def scenario(pool: Pool) -> UUID:
        world = await make_world(pool)
        async with pool.connection() as conn:
            rid = await repo.create_run(
                conn,
                build_id=IndexBuildId(world.build_id),
                config_hash="h",
                dataset=golden.dataset,
                dataset_version=golden.version,
                split="dev",
                git_commit=COMMIT,
                environment={},
                questions=list(golden.questions),
                mode="answer",
            )
            for q in golden.questions:
                trace = Trace(
                    origin="eval",
                    build_id=IndexBuildId(world.build_id),
                    config_hash="h",
                    query=q.id,
                    vector=VectorStage(hits=(), ms=1.0),
                    context=ContextStage(chunks=(), history_turns=0, dropped_turns=0, tokens=0),
                )
                tid = await repo.complete_item(conn, rid, q.id, trace)
                pair = claims.get(q.id, (2, 1))
                values = {
                    am.ABSTAINED: float(q.id in ("gb-4", "gb-7")),
                    am.VERIFY_PARSE_ERROR: float(pair is None),
                    am.CLAIMS_TOTAL: None if pair is None else float(pair[0]),
                    "claims_supported": None if pair is None else float(pair[1]),
                }
                for name, value in values.items():
                    await conn.execute(
                        "INSERT INTO metric_values (trace_id, metric, metric_version,"
                        " params_hash, params, value) VALUES (%s, %s, %s, %s, '{}', %s)",
                        (tid, name, am.ANSWER_METRIC_VERSION, ANSWER_PARAMS_HASH, value),
                    )
        return UUID(str(rid))

    rid = run_async(migrated_db_url, scenario)

    def get_splits() -> Any:
        r = client.get(f"/api/v1/runs/{rid}")
        assert r.status_code == 200, r.text
        return RunDetailOut.model_validate(r.json()).model_dump(by_alias=True)["answer"]["splits"]

    s = get_splits()
    assert (s["unlabelled_query_language"], s["unlabelled_register"]) == (0, 0)
    en, bn = s["by_query_language"]
    assert (en["language"], en["n_questions"], en["n_items"]) == ("en", 3, 3)
    assert (en["abstention"]["precision"], en["abstention"]["recall"]) == (None, None)
    assert en["verdicts"]["micro"]["supported"] == 0.5
    assert (bn["language"], bn["n_questions"], bn["n_items"]) == ("bn", 5, 5)
    assert (bn["abstention"]["precision"], bn["abstention"]["recall"]) == (0.5, 1.0)
    assert bn["verdicts"]["micro"]["supported"] == 0.75
    assert bn["verify_parse_error"] == {"rate": 0.2, "n": 5}
    assert [(c["register"], c["n_items"]) for c in s["by_register"]] == [
        ("standard", 6),
        ("colloquial", 1),
        ("dialect", 1),
    ]

    with psycopg.connect(migrated_db_url) as conn:
        conn.execute(
            "UPDATE run_items SET question_language = NULL WHERE run_id = %s"
            " AND question_id = 'gb-8'",
            (rid,),
        )
    s = get_splits()
    assert (s["unlabelled_query_language"], s["unlabelled_register"]) == (1, 0)
    assert s["by_query_language"][0]["n_items"] == 2


def test_summarise_edge_cases() -> None:
    from evidencerag.adapters.storage.runs_read import AnswerItem

    summarise = am.summarise

    empty = summarise([])
    assert empty["abstention"]["precision"] is None and empty["abstention"]["recall"] is None
    assert empty["verdicts"]["micro"]["supported"] is None
    assert empty["verdicts"]["macro_supported_share"] == {"mean": None, "n": 0}
    assert empty["verify_parse_error"] == {"rate": None, "n": 0}

    def item(
        qid: str,
        answerable: bool,
        finish: str,
        total: float | None,
        supported: float | None,
        *,
        abstained: float = 0,
        parse_error: float | None = 0,
        citations: float = 0,
        unresolved: float = 0,
    ) -> AnswerItem:
        values: dict[str, float | None] = {
            "abstained": abstained,
            "claims_total": total,
            "claims_supported": supported,
            "verify_parse_error": parse_error,
            "citations": citations,
            "citations_unresolved": unresolved,
        }
        return AnswerItem(
            question_id=qid, answerable=answerable, finish_reason=finish, values=values
        )

    # q1 answerable: 3 of 4 claims supported (0.75); q2 answerable: 1 of 2 (0.5); macro 0.625.
    # q3 unanswerable abstains: claims 0, ignored by the macro. q4 has no verify: claims NULL.
    # micro supported = 4 / 6; one `length` answer; 1 parse error among 4 verified = 0.25
    # (q5 was never verified: NULL, not counted).
    items = [
        item("q1", True, "stop", 4, 3, citations=4, unresolved=1),
        item("q2", True, "length", 2, 1, citations=2),
        item("q3", False, "stop", 0, 0, abstained=1),
        item("q4", False, "stop", None, None, parse_error=1),
        item("q5", True, "stop", None, None, parse_error=None),
    ]
    out = summarise(items)
    assert out["abstention"] == {
        "n_unanswerable": 2,
        "n_answerable": 3,
        "tp": 1,
        "fp": 0,
        "fn": 1,
        "n_abstained": 1,
        "precision": 1.0,
        "recall": 0.5,
    }
    assert out["verdicts"]["claims_total"] == 6 and out["verdicts"]["n_questions"] == 3
    assert out["verdicts"]["micro"]["supported"] == pytest.approx(4 / 6)
    assert out["verdicts"]["macro_supported_share"] == {"mean": pytest.approx(0.625), "n": 2}
    assert out["verify_parse_error"] == {"rate": 0.25, "n": 4}
    assert out["length_count"] == 1
    assert out["citations"] == {"total": 6, "unresolved": 1}
