"""LLM judges over stored answer traces: idempotent writes, family refusal, cap, replay (EVAL-7).

World (run_fixtures): chunks a0 = "alpha_0001", a1 = "beta__0002". Traces carry the answer-run
shape of docs/design/answer-eval-runs.md (``generate.text``, ``context.chunks``):
* fa-001 answerable: answers "alpha [c1]." over (a0, a1)  -> correctness + faithfulness judged
* fa-002 answerable: answer cites [c2] only               -> faithfulness still sees c1 and c2
* fa-003 unanswerable: abstains                           -> both metrics NULL (no call)
So 2 + 2 = 4 calls on a fresh run; a second run makes 0; the cache replays after the rows are gone.
"""

import json
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.llm_cache import PgLLMCacheStore
from evidencerag.core.judges import CORRECTNESS_RUBRIC_VERSION, FAITHFULNESS_RUBRIC_VERSION
from evidencerag.core.llm import Completion, LLMProviderError, Message
from evidencerag.domain.answer import ABSTAIN_PHRASE
from evidencerag.domain.ids import IndexBuildId
from evidencerag.services import judges
from evidencerag.services.errors import JudgeRefused

pytestmark = pytest.mark.integration

GENERATOR = "erag-qwen3.5-4b-q4km"
JUDGE = "erag-gemma4-e4b-q4km"


class ScriptedJudge:
    """Answers each rubric with a fixed label; records every prompt it receives."""

    def __init__(self, correctness: str = "partial", faithfulness: str = "faithful") -> None:
        self.labels = {"correctness": correctness, "faithfulness": faithfulness}
        self.prompts: list[list[Message]] = []
        self.fail_next = 0

    async def complete(self, messages: list[Message], model: str, **kwargs: Any) -> Completion:
        self.prompts.append(messages)
        if self.fail_next:
            self.fail_next -= 1
            raise LLMProviderError("boom")
        assert kwargs.get("seed") == 42
        kind = "correctness" if "reference answer" in messages[0].content else "faithfulness"
        return Completion(json.dumps({"label": self.labels[kind]}), model, None, "stop", 0.0)


def golden_rows() -> list[dict[str, Any]]:
    return [
        question("fa-001", "q one", "direct", [("a.md", "alpha_0001")]),
        question("fa-002", "q two", "direct", [("a.md", "beta__0002")]),
        question("fa-003", "q three", "unanswerable"),
    ]


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    return load_golden(write_golden(tmp_path, golden_rows()))


async def seed(
    pool: Pool, golden: GoldenSet, *, with_text: bool = True, bogus_chunk: str | None = None
) -> tuple[UUID, dict[str, UUID]]:
    world = await make_world(pool)
    answers = {
        "fa-001": ("alpha [c1].", ["a0", "a1"]),
        "fa-002": ("beta [c2].", ["a0", "a1"]),
        "fa-003": (ABSTAIN_PHRASE, ["a0", "a1"]),
    }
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
        traces: dict[str, UUID] = {}
        for qid, (text, chunks) in answers.items():
            gen: dict[str, Any] = {"model": GENERATOR, "finish_reason": "stop"}
            if with_text:
                gen["text"] = text
            stages = {
                "generate": gen,
                "context": {
                    "chunks": [str(world.chunk[c]) for c in chunks]
                    if bogus_chunk is None or qid != "fa-001"
                    else [bogus_chunk]
                },
            }
            cur = await conn.execute(
                "INSERT INTO traces (origin, build_id, config_hash, query, stages,"
                " schema_version, det_hash) VALUES ('eval', %s, 'h', %s, %s::jsonb, 1, %s)"
                " RETURNING id",
                (world.build_id, qid, json.dumps(stages), uuid.uuid4().hex),
            )
            row = await cur.fetchone()
            assert row is not None
            traces[qid] = row[0]
            await conn.execute(
                "UPDATE run_items SET status = 'done', trace_id = %s"
                " WHERE run_id = %s AND question_id = %s",
                (row[0], rid, qid),
            )
    return rid, traces


async def values(
    pool: Pool, rid: UUID
) -> dict[tuple[str, str], tuple[float | None, dict[str, Any]]]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT i.question_id, m.metric, m.value, m.params FROM metric_values m"
            " JOIN run_items i ON i.trace_id = m.trace_id WHERE i.run_id = %s",
            (rid,),
        )
        return {(r[0], r[1]): (r[2], r[3]) for r in await cur.fetchall()}


def test_writes_judge_metrics_idempotently(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden)
        fake = ScriptedJudge()
        llm = CachedLLMClient(fake, PgLLMCacheStore(pool), namespace="t")  # type: ignore[arg-type]
        first = await judges.judge_run(pool, run_id=rid, golden=golden, llm=llm, judge_model=JUDGE)
        assert (first.calls, first.written, first.not_applicable, first.stopped) == (4, 6, 2, None)
        got = await values(pool, rid)
        cp = {"judge_model": JUDGE, "rubric_version": CORRECTNESS_RUBRIC_VERSION}
        fp = {"judge_model": JUDGE, "rubric_version": FAITHFULNESS_RUBRIC_VERSION}
        assert got[("fa-001", "judge_correctness")] == (0.5, cp)
        assert got[("fa-002", "judge_correctness")] == (0.5, cp)
        assert got[("fa-001", "judge_faithfulness")] == (1.0, fp)
        assert got[("fa-003", "judge_correctness")][0] is None  # unanswerable
        assert got[("fa-003", "judge_faithfulness")][0] is None  # abstention
        assert len(got) == 6
        # Faithfulness always sees every retrieved chunk, in order, whatever the answer cites.
        faith = [p[1].content for p in fake.prompts if "retrieved passages" in p[0].content]
        assert len(faith) == 2
        for user in faith:
            assert user.index('id="c1">alpha_0001') < user.index('id="c2">beta__0002')
        # One llm_calls row per call, stage judge, with the call's cache flag.
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT provider, model, cache_hit, length(prompt_hash) FROM llm_calls"
                " WHERE stage = 'judge'"
            )
            rows = await cur.fetchall()
        assert sorted(rows) == [("openai", JUDGE, False, 64)] * 4

        second = await judges.judge_run(pool, run_id=rid, golden=golden, llm=llm, judge_model=JUDGE)
        assert (second.calls, second.written, second.existing) == (0, 0, 6)
        assert len(fake.prompts) == 4 and await values(pool, rid) == got

    run_async(migrated_db_url, scenario)


def test_cache_replays_without_new_model_calls(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden)
        fake = ScriptedJudge()
        llm = CachedLLMClient(fake, PgLLMCacheStore(pool), namespace="t")  # type: ignore[arg-type]
        await judges.judge_run(pool, run_id=rid, golden=golden, llm=llm, judge_model=JUDGE)
        async with pool.connection() as conn:
            await conn.execute("DELETE FROM metric_values")
        again = await judges.judge_run(pool, run_id=rid, golden=golden, llm=llm, judge_model=JUDGE)
        assert (again.calls, again.cache_hits, again.written) == (0, 4, 6)
        assert len(fake.prompts) == 4
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT cache_hit, count(*) FROM llm_calls WHERE stage = 'judge' GROUP BY 1"
            )
            assert sorted(await cur.fetchall()) == [(False, 4), (True, 4)]

    run_async(migrated_db_url, scenario)


def test_same_family_judge_is_refused(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden)
        fake = ScriptedJudge()
        with pytest.raises(JudgeRefused, match="family"):
            await judges.judge_run(
                pool,
                run_id=rid,
                golden=golden,
                llm=fake,
                judge_model="qwen3-8b",  # type: ignore[arg-type]
            )
        assert fake.prompts == [] and await values(pool, rid) == {}

    run_async(migrated_db_url, scenario)


def test_run_without_answer_text_is_refused(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden, with_text=False)
        with pytest.raises(JudgeRefused, match="no stored answers"):
            await judges.judge_run(
                pool,
                run_id=rid,
                golden=golden,
                llm=ScriptedJudge(),
                judge_model=JUDGE,  # type: ignore[arg-type]
            )

    run_async(migrated_db_url, scenario)


def test_call_cap_stops_and_a_rerun_resumes(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden)
        fake = ScriptedJudge()
        llm = CachedLLMClient(fake, PgLLMCacheStore(pool), namespace="t")  # type: ignore[arg-type]
        kw: dict[str, Any] = {"run_id": rid, "golden": golden, "llm": llm, "judge_model": JUDGE}
        capped = await judges.judge_run(pool, max_llm_calls=3, **kw)
        assert (capped.calls, capped.stopped) == (3, "call_cap")
        rest = await judges.judge_run(pool, **kw)
        assert (rest.calls, rest.stopped) == (1, None) and len(fake.prompts) == 4
        assert len(await values(pool, rid)) == 6

    run_async(migrated_db_url, scenario)


def test_cap_equal_to_needed_calls_is_not_a_stop_and_cache_hits_are_free(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden)
        llm = CachedLLMClient(ScriptedJudge(), PgLLMCacheStore(pool), namespace="t")  # type: ignore[arg-type]
        kw: dict[str, Any] = {"run_id": rid, "golden": golden, "llm": llm, "judge_model": JUDGE}
        exact = await judges.judge_run(pool, max_llm_calls=4, **kw)
        assert (exact.calls, exact.stopped) == (4, None)
        again = await judges.judge_run(pool, max_llm_calls=1, **kw)
        assert (again.calls, again.stopped) == (0, None)

    run_async(migrated_db_url, scenario)


def test_bad_reply_writes_nothing_and_errors_are_counted(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden)
        kw: dict[str, Any] = {"run_id": rid, "golden": golden, "judge_model": JUDGE}
        bad = await judges.judge_run(
            pool,
            llm=ScriptedJudge(correctness="great"),
            which=["correctness"],
            **kw,  # type: ignore[arg-type]
        )
        assert (bad.parse_errors, bad.written) == (2, 1)  # only fa-003's NULL row
        flaky = ScriptedJudge()
        flaky.fail_next = 1
        out = await judges.judge_run(pool, llm=flaky, which=["correctness"], **kw)  # type: ignore[arg-type]
        assert (out.llm_errors, out.written, out.stopped) == (1, 1, None)
        # The failed item is retried on the next run: 2 correctness rows now exist in total.
        rows = [k for k in await values(pool, rid) if k[1] == "judge_correctness"]
        assert sorted(rows) == [("fa-002", "judge_correctness"), ("fa-003", "judge_correctness")]

    run_async(migrated_db_url, scenario)


def test_a_parse_error_still_logs_the_call(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        rid, _ = await seed(pool, golden)
        kw: dict[str, Any] = {"run_id": rid, "golden": golden, "judge_model": JUDGE}
        await judges.judge_run(
            pool,
            llm=ScriptedJudge(correctness="great"),
            which=["correctness"],
            **kw,  # type: ignore[arg-type]
        )
        async with pool.connection() as conn:
            cur = await conn.execute("SELECT count(*) FROM llm_calls WHERE stage = 'judge'")
            row = await cur.fetchone()
        assert row is not None and row[0] == 2  # the two unparseable replies were still calls

    run_async(migrated_db_url, scenario)


def test_missing_chunk_text_raises(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        # A retrieved chunk that no longer resolves: fail loudly, never judge against "".
        rid, _ = await seed(pool, golden, bogus_chunk=str(uuid.uuid4()))
        with pytest.raises(LookupError, match="missing"):
            await judges.judge_run(
                pool,
                run_id=rid,
                golden=golden,
                llm=ScriptedJudge(),  # type: ignore[arg-type]
                judge_model=JUDGE,
                which=["faithfulness"],
            )

    run_async(migrated_db_url, scenario)
