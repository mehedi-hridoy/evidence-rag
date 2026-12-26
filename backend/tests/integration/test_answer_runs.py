"""#124: answer-mode evaluation runs (ADR-0040), against real Postgres and the fake LLM."""

import dataclasses
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from run_fixtures import make_world, question, run_async, write_golden
from typer.testing import CliRunner

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.llm_cache import PgLLMCacheStore
from evidencerag.adapters.verifiers.entailment import FakeEntailment
from evidencerag.adapters.verifiers.factory import make_multilingual_verifier, make_verifier
from evidencerag.adapters.verifiers.llm_verifier import LlmVerifier
from evidencerag.adapters.verifiers.verifier import EntailmentVerifier
from evidencerag.core.evaluation.split import Split
from evidencerag.core.language import has_bengali
from evidencerag.core.llm import Delta, LLMBadRequestError, LLMProviderError, Message
from evidencerag.domain.pipeline import MultilingualVerifyConfig, VerifyConfig
from evidencerag.domain.verification import LlmCallRecord, VerifyOutcome
from evidencerag.interfaces import cli, cli_runs
from evidencerag.services import runs
from evidencerag.services.engine import EngineDeps
from evidencerag.services.errors import CostCapExceeded, RunMismatch
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

CONFIG: dict[str, Any] = {
    "retrieval_k": 4,
    "budget_tokens": 3,
    "model": "fake-model",
    "verify": {"kind": "fake"},
}
COMMIT = "abc123"
NS = "fake"


class Crash(BaseException):
    pass


class CrashingLLM(FakeLLMClient):
    """Behaves like the fake, but crashes the process on the n-th stream call."""

    def __init__(self, crash_on: int) -> None:
        super().__init__()
        self.crash_on = crash_on

    async def stream(self, messages: list[Message], model: str, **kw: Any) -> AsyncGenerator[Delta]:
        if self.calls + 1 == self.crash_on:
            self.calls += 1
            raise Crash
        async for d in super().stream(messages, model, **kw):
            yield d


class ExtraCallVerifier:
    """Claims to be the fake verifier but makes one uncached 'LLM call' per answer."""

    name = "fake"
    identity = {
        "verifier": "fake",
        "model": None,
        "revision": None,
        "thresholds": {"supported": 0.5, "misattributed": 0.5},
    }

    async def verify(self, claims: Any, chunks_by_id: Any) -> VerifyOutcome:
        call = LlmCallRecord(
            stage="verify",
            model="m",
            prompt_hash="h",
            input_tokens=None,
            output_tokens=None,
            ms=1.0,
            cost_usd=None,
            cache_hit=False,
        )
        return VerifyOutcome(verdicts=(), call=call)


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 13)]
    return load_golden(write_golden(tmp_path, rows))


def make_engine(pool: Pool, inner: FakeLLMClient, ns: str = NS) -> EngineDeps:
    return EngineDeps(
        pool=pool,
        query_embedder=FakeEmbedder(),
        llm=CachedLLMClient(inner, PgLLMCacheStore(pool), namespace=ns),
    )


def verifier_for(deps: EngineDeps, cfg: dict[str, Any] | None = None) -> Any:
    return make_verifier(
        VerifyConfig(**(cfg or CONFIG["verify"])), llm=deps.llm, default_model="fake-model"
    )


async def start(
    pool: Pool,
    build_id: UUID,
    golden: GoldenSet,
    deps: EngineDeps,
    body: dict[str, Any] = CONFIG,
    verifier: Any = None,
) -> UUID:
    return await runs.start_run(
        pool,
        build_id=build_id,
        config_body=body,
        golden=golden,
        split=Split.DEV,
        git_commit=COMMIT,
        mode="answer",
        verifier=verifier or (verifier_for(deps, body.get("verify")) if "verify" in body else None),
        llm=deps.llm,
    )


async def execute(
    pool: Pool, run_id: UUID, golden: GoldenSet, deps: EngineDeps, **kw: Any
) -> runs.RunOutcome:
    body = kw.pop("body", CONFIG)
    return await runs.execute_run(
        pool,
        run_id=run_id,
        config_body=body,
        golden=golden,
        embedder=FakeEmbedder(),
        git_commit=COMMIT,
        mode=kw.pop("mode", "answer"),
        engine=kw.pop("engine", deps),
        verifier=kw.pop(
            "verifier", verifier_for(deps, body.get("verify")) if "verify" in body else None
        ),
        verify_timeout_s=120.0,
        sleep=kw.pop("sleep", _no_sleep),
        **kw,
    )


async def _no_sleep(_: float) -> None:
    return None


async def item_status(pool: Pool, run_id: UUID) -> dict[str, int]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT status, count(*) FROM run_items WHERE run_id = %s GROUP BY status", (run_id,)
        )
        return {r[0]: int(r[1]) for r in await cur.fetchall()}


async def det_hashes(pool: Pool, run_id: UUID) -> dict[str, str]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT ri.question_id, t.det_hash FROM run_items ri"
            " JOIN traces t ON t.id = ri.trace_id WHERE ri.run_id = %s",
            (run_id,),
        )
        return {r[0]: r[1] for r in await cur.fetchall()}


def test_answer_run_writes_generate_verify_and_llm_calls(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        deps = make_engine(pool, FakeLLMClient())
        rid = await start(pool, world.build_id, golden, deps)
        out = await execute(pool, rid, golden, deps)
        n = len(golden.split(Split.DEV))
        assert (out.status, out.done, out.failed) == ("completed", n, 0)
        async with pool.connection() as conn:
            run = await repo.get_run(conn, rid)
            assert run is not None and run.mode == "answer"
            items = await repo.done_items(conn, rid)
            for _q, tid in items:
                t = await repo.get_trace(conn, tid)
                assert t is not None and t.generate is not None and t.verify is not None
                assert t.generate.text and t.generate.prompt_hash
                assert t.generate.output_chars == len(t.generate.text)
                assert t.verify.verdicts is not None and t.verify.error is None
                assert t.verify.claims == len(t.verify.verdicts) > 0
                calls = await repo.list_llm_calls(conn, tid)
                assert [c.stage for c in calls] == ["generate"]  # fake verifier makes no call
                assert calls[0].cache_hit is False
            # the stored stage JSON carries the documented keys
            cur = await conn.execute(
                "SELECT stages->'generate'->>'prompt_hash',"
                " stages->'verify'->'verdicts'->0->>'verdict' FROM traces LIMIT 1"
            )
            row = await cur.fetchone()
            assert row is not None and row[0] and row[1]

    run_async(migrated_db_url, scenario)


def test_second_identical_run_is_all_cache_hits_with_equal_det_hash(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        inner = FakeLLMClient()
        deps = make_engine(pool, inner)
        first = await start(pool, world.build_id, golden, deps)
        await execute(pool, first, golden, deps)
        calls_after_first = inner.calls
        assert calls_after_first == len(golden.split(Split.DEV))
        second = await start(pool, world.build_id, golden, deps)
        await execute(pool, second, golden, deps)
        assert inner.calls == calls_after_first  # nothing reached the provider
        assert await det_hashes(pool, first) == await det_hashes(pool, second)
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT cache_hit, count(*) FROM llm_calls lc JOIN run_items ri"
                " ON ri.trace_id = lc.trace_id WHERE ri.run_id = %s GROUP BY cache_hit",
                (second,),
            )
            assert {r[0]: int(r[1]) for r in await cur.fetchall()} == {True: calls_after_first}

    run_async(migrated_db_url, scenario)


def test_resume_after_crash_completes_only_missing_items(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        n = len(golden.split(Split.DEV))
        crashing = make_engine(pool, CrashingLLM(crash_on=3))
        rid = await start(pool, world.build_id, golden, crashing)
        with pytest.raises(Crash):
            await execute(pool, rid, golden, crashing)
        assert await item_status(pool, rid) == {"done": 2, "pending": n - 2}
        inner = FakeLLMClient()
        out = await execute(pool, rid, golden, make_engine(pool, inner))
        assert (out.status, out.done) == ("completed", n - 2)
        assert inner.calls == n - 2  # the two finished items were not redone
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT count(*) FROM llm_calls WHERE trace_id IN"
                " (SELECT trace_id FROM run_items WHERE run_id = %s)",
                (rid,),
            )
            row = await cur.fetchone()
            assert row is not None and row[0] == n  # one per item, no orphans

    run_async(migrated_db_url, scenario)


def test_llm_error_fails_item_and_retry_failed_fixes_it(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        n = len(golden.split(Split.DEV))
        bad = FakeLLMClient(fail_after_tokens=0, failure=LLMBadRequestError("nope"))
        deps = make_engine(pool, bad)
        rid = await start(pool, world.build_id, golden, deps)
        out = await execute(pool, rid, golden, deps)
        assert out.failed == 5 and out.status == "incomplete"  # 5 consecutive failures stop it
        assert await item_status(pool, rid) == {"failed": 5, "pending": n - 5}
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT error FROM run_items WHERE run_id = %s AND status = 'failed' LIMIT 1",
                (rid,),
            )
            row = await cur.fetchone()
            assert row is not None and row[0].startswith("llm_bad_request:")
        fixed = await execute(
            pool, rid, golden, make_engine(pool, FakeLLMClient()), retry_failed=True
        )
        assert (fixed.status, fixed.done, fixed.unfinished) == ("completed", n, 0)

    run_async(migrated_db_url, scenario)


def test_retryable_llm_error_is_retried_after_2s_and_8s(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        slept: list[float] = []

        async def sleep(s: float) -> None:
            slept.append(s)

        flaky = FakeLLMClient(fail_after_tokens=0, failure=LLMProviderError("503"))
        deps = make_engine(pool, flaky)
        rid = await start(pool, world.build_id, golden, deps)
        out = await execute(pool, rid, golden, deps, sleep=sleep)
        assert out.failed == 5
        assert slept == [2.0, 8.0] * 5  # 2 retries per item
        assert flaky.calls == 3 * 5  # first try plus two retries

    run_async(migrated_db_url, scenario)


def test_cost_cap_refuses_up_front_and_stops_mid_run(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        n = len(golden.split(Split.DEV))
        deps = make_engine(pool, FakeLLMClient())
        rid = await start(pool, world.build_id, golden, deps)
        with pytest.raises(CostCapExceeded):
            await execute(pool, rid, golden, deps, max_llm_calls=n - 1)
        assert await item_status(pool, rid) == {"pending": n}  # nothing started
        # mid-run: the verifier makes a second uncached call per item, beyond the estimate
        extra = ExtraCallVerifier()
        rid = await start(pool, world.build_id, golden, deps, verifier=extra)
        out = await execute(pool, rid, golden, deps, verifier=extra, max_llm_calls=8)
        assert out.done == 4 and out.status == "incomplete" and out.unfinished == n - 4

    run_async(migrated_db_url, scenario)


def test_cap_counts_only_uncached_calls(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        n = len(golden.split(Split.DEV))
        deps = make_engine(pool, FakeLLMClient())
        first = await start(pool, world.build_id, golden, deps)
        await execute(pool, first, golden, deps)
        second = await start(pool, world.build_id, golden, deps)
        out = await execute(pool, second, golden, deps, max_llm_calls=n)
        assert out.status == "completed"

    run_async(migrated_db_url, scenario)


def test_mode_and_verifier_mismatches_raise_run_mismatch(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        deps = make_engine(pool, FakeLLMClient())
        retrieval_body = {"retrieval_k": 4, "budget_tokens": 3, "model": "fake-model"}
        rid = await start(pool, world.build_id, golden, deps)
        # answer run resumed as a retrieval run
        with pytest.raises(RunMismatch, match="mode"):
            await execute(pool, rid, golden, deps, mode="retrieval", engine=None, verifier=None)
        # same block, different verifier identity than the one the run started with
        other = make_verifier(
            VerifyConfig(kind="fake", supported_threshold=0.9), llm=deps.llm, default_model="m"
        )
        with pytest.raises(RunMismatch, match="verifier"):
            await execute(pool, rid, golden, deps, verifier=other)
        # a verifier that is not the one the block names
        with pytest.raises(RunMismatch, match="differs from config"):
            await execute(
                pool,
                rid,
                golden,
                deps,
                verifier=make_verifier(VerifyConfig(kind="llm"), llm=deps.llm, default_model="m"),
            )
        # no verifier although the block asks for one
        with pytest.raises(RunMismatch, match="no verifier"):
            await execute(pool, rid, golden, deps, verifier=None)
        # different cache namespace
        other_ns = make_engine(pool, FakeLLMClient(), "other")
        with pytest.raises(RunMismatch, match="llm_namespace"):
            await runs.execute_run(
                pool, run_id=rid, config_body=CONFIG, golden=golden, embedder=FakeEmbedder(),
                git_commit=COMMIT, mode="answer", engine=other_ns,
                verifier=verifier_for(deps), verify_timeout_s=120.0,
            )  # fmt: skip
        # a retrieval run resumed as answer
        plain = await runs.start_run(
            pool, build_id=world.build_id, config_body=retrieval_body, golden=golden,
            split=Split.DEV, git_commit=COMMIT,
        )  # fmt: skip
        with pytest.raises(RunMismatch, match="mode"):
            await execute(pool, plain, golden, deps, body=retrieval_body)
        # a retrieval run refuses a verify block
        with pytest.raises(RunMismatch, match="verify block"):
            await runs.start_run(
                pool, build_id=world.build_id, config_body=CONFIG, golden=golden,
                split=Split.DEV, git_commit=COMMIT,
            )  # fmt: skip

    run_async(migrated_db_url, scenario)


def test_cli_answer_run_and_exit_code_2_on_cap(
    tmp_path: Path, migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", migrated_db_url)
    monkeypatch.setenv("EVIDENCERAG_EMBEDDER", "fake")
    world = run_async(migrated_db_url, make_world)
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 6)]
    golden = write_golden(tmp_path, rows)
    cfg = tmp_path / "a.yaml"
    cfg.write_text(
        "name: ans\nretrieval_k: 4\nbudget_tokens: 3\nmodel: fake-model\nverify:\n  kind: fake\n"
    )
    runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})
    args = ["run", "--golden", str(golden), "--build", str(world.build_id), "--config", str(cfg)]

    capped = runner.invoke(cli.app, [*args, "--answer", "--max-llm-calls", "1"])
    assert capped.exit_code == 2 and "exceed the cap" in capped.output, capped.output

    ok = runner.invoke(cli.app, [*args, "--answer"])
    assert ok.exit_code == 0 and "completed" in ok.output, ok.output
    with psycopg.connect(migrated_db_url) as conn:
        assert conn.execute("SELECT mode FROM runs").fetchall() == [("answer",)]
    again = runner.invoke(cli.app, [*args, "--answer"])  # second identical run: all replayed
    assert again.exit_code == 0, again.output
    with psycopg.connect(migrated_db_url) as conn:
        misses = conn.execute("SELECT count(*) FROM llm_calls WHERE NOT cache_hit").fetchone()
        hits = conn.execute("SELECT count(*) FROM llm_calls WHERE cache_hit").fetchone()
    assert misses is not None and hits is not None and misses[0] == hits[0] > 0

    # resuming an answer run without --answer is a mismatch: exit code 2
    with psycopg.connect(migrated_db_url) as conn:
        rid = conn.execute("SELECT id FROM runs LIMIT 1").fetchone()
    assert rid is not None
    bad = runner.invoke(cli.app, ["run", "--golden", str(golden), "--resume", str(rid[0])])
    assert bad.exit_code == 2, bad.output


def test_start_run_environment_cannot_overwrite_verifier_or_namespace(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        deps = make_engine(pool, FakeLLMClient())
        rid = await runs.start_run(
            pool, build_id=world.build_id, config_body=CONFIG, golden=golden, split=Split.DEV,
            git_commit=COMMIT, mode="answer", verifier=verifier_for(deps), llm=deps.llm,
            environment={"verifier": "forged", "llm_namespace": "forged", "extra": 1},
        )  # fmt: skip
        async with pool.connection() as conn:
            run = await repo.get_run(conn, rid)
        assert run is not None
        assert run.environment["llm_namespace"] == NS == deps.llm.namespace  # type: ignore[attr-defined]
        assert run.environment["verifier"]["verifier"] == "fake"
        assert run.environment["extra"] == 1

    run_async(migrated_db_url, scenario)


def test_variance_namespaces_replay_and_stable_sample(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    from evidencerag.services import variance

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        inner = FakeLLMClient()
        base = make_engine(pool, inner)
        base_llm = base.llm
        assert isinstance(base_llm, CachedLLMClient)
        namespaces: list[str] = []

        def setup(suffix: str) -> tuple[EngineDeps, Any]:
            llm = base_llm.with_namespace_suffix(suffix)
            namespaces.append(llm.namespace)
            deps = EngineDeps(pool=pool, query_embedder=FakeEmbedder(), llm=llm)
            return deps, verifier_for(deps)

        async def go(max_calls: int = 200) -> variance.VarianceOutcome:
            return await variance.run_variance(
                pool,
                repeats=3,
                sample=4,
                seed=5,
                tag="t",
                build_id=world.build_id,
                config_body=CONFIG,
                config_name="v",
                golden=golden,
                split=Split.DEV,
                git_commit=COMMIT,
                embedder=FakeEmbedder(),
                setup=setup,
                max_llm_calls=max_calls,
                verify_timeout_s=120.0,
            )

        first = await go()
        assert namespaces == [f"fake|variance:t:{i}" for i in range(3)]
        assert first.fresh_calls == (4, 4, 4) and inner.calls == 12  # independent samples
        assert len(first.question_ids) == 4
        second = await go()
        assert second.fresh_calls == (0, 0, 0) and inner.calls == 12  # replay
        assert second.question_ids == first.question_ids
        assert second.summary == first.summary and first.summary
        calls_before = inner.calls
        with pytest.raises(CostCapExceeded):  # whole job up front: 3 x 4 x 1 > cap 8
            await variance.run_variance(
                pool, repeats=3, sample=4, seed=5, tag="w", build_id=world.build_id,
                config_body=CONFIG, config_name="v", golden=golden, split=Split.DEV,
                git_commit=COMMIT, embedder=FakeEmbedder(), setup=setup,
 max_llm_calls=8, verify_timeout_s=120.0,
            )  # fmt: skip
        assert inner.calls == calls_before and namespaces[-1] == "fake|variance:t:2"
        shared = await variance.run_variance(  # 2 x 4 x 1 == cap 8: one budget over both repeats
            pool, repeats=2, sample=4, seed=5, tag="x", build_id=world.build_id,
            config_body=CONFIG, config_name="v", golden=golden, split=Split.DEV,
            git_commit=COMMIT, embedder=FakeEmbedder(), setup=setup,
 max_llm_calls=8, verify_timeout_s=120.0,
        )  # fmt: skip
        assert shared.fresh_calls == (4, 4) and shared.statuses == ("completed",) * 2
        with pytest.raises(CostCapExceeded):  # single repeat: 4 questions x 1 > cap 3
            await variance.run_variance(
                pool,
                repeats=1,
                sample=4,
                seed=5,
                tag="u",
                build_id=world.build_id,
                config_body=CONFIG,
                config_name="v",
                golden=golden,
                split=Split.DEV,
                git_commit=COMMIT,
                embedder=FakeEmbedder(),
                setup=setup,
                max_llm_calls=3,
            )

    run_async(migrated_db_url, scenario)


ML_CONFIG: dict[str, Any] = {
    **CONFIG,
    "verify": {"kind": "nli", "multilingual": {"kind": "fake", "supported_threshold": 0.7}},
}


class BanglaLLM(FakeLLMClient):
    """Answers a Bangla question in Bangla, citing the first context block."""

    async def stream(self, messages: list[Message], model: str, **kw: Any) -> AsyncGenerator[Delta]:
        bangla = any(has_bengali(m.content) for m in messages)
        self._answer = "পদ্মা সেতু বাংলাদেশে অবস্থিত [c1]." if bangla else None
        async for d in super().stream(messages, model, **kw):
            yield d


def ml_verifiers(deps: EngineDeps) -> tuple[Any, Any]:
    """An "nli" primary backed by the fake entailment (no model download) and the fake
    multilingual verifier."""
    primary = EntailmentVerifier(FakeEntailment(), name="nli")
    multi = make_multilingual_verifier(
        MultilingualVerifyConfig(kind="fake", supported_threshold=0.7),
        llm=deps.llm,
        default_model="fake-model",
    )
    return primary, multi


async def start_ml(
    pool: Pool, build_id: UUID, golden: GoldenSet, deps: EngineDeps, primary: Any, multi: Any
) -> UUID:
    return await runs.start_run(
        pool,
        build_id=build_id,
        config_body=ML_CONFIG,
        golden=golden,
        split=Split.DEV,
        git_commit=COMMIT,
        mode="answer",
        verifier=primary,
        multilingual_verifier=multi,
        llm=deps.llm,
    )


def test_bangla_items_route_to_the_multilingual_verifier(
    migrated_db_url: str, tmp_path: Path
) -> None:
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 9)]
    rows += [question(f"fa-{i:03d}", f"পদ্মা সেতু {i} কোথায়?") for i in range(9, 17)]
    golden = load_golden(write_golden(tmp_path, rows))
    bangla = {q.id for q in golden.split(Split.DEV) if has_bengali(q.text)}
    assert bangla and len(bangla) < len(golden.split(Split.DEV))

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        deps = make_engine(pool, BanglaLLM())
        primary, multi = ml_verifiers(deps)
        rid = await start_ml(pool, world.build_id, golden, deps, primary, multi)
        engine = dataclasses.replace(deps, multilingual_verifier=multi)
        out = await execute(
            pool, rid, golden, deps, body=ML_CONFIG, engine=engine, verifier=primary
        )
        assert out.status == "completed"
        async with pool.connection() as conn:
            run = await repo.get_run(conn, rid)
            assert run is not None
            assert run.environment["multilingual_verifier"]["verifier"] == "fake"
            for qid, tid in await repo.done_items(conn, rid):
                t = await repo.get_trace(conn, tid)
                assert t is not None and t.verify is not None
                assert t.verify.error is None and t.verify.verdicts
                assert t.verify.verifier == ("fake" if qid in bangla else "nli")
                assert t.verify.language == ("bn" if qid in bangla else "en")
                # thresholds come from the verifier that ran, not always the primary
                assert t.verify.thresholds is not None
                assert dict(t.verify.thresholds)["supported"] == (0.7 if qid in bangla else 0.5)

    run_async(migrated_db_url, scenario)


def test_missing_or_changed_multilingual_verifier_is_refused(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        deps = make_engine(pool, FakeLLMClient())
        primary, multi = ml_verifiers(deps)
        with pytest.raises(RunMismatch, match="multilingual"):
            await start_ml(pool, world.build_id, golden, deps, primary, None)
        async with pool.connection() as conn:
            cur = await conn.execute("SELECT count(*) FROM runs")
            row = await cur.fetchone()
            assert row is not None and row[0] == 0
        rid = await start_ml(pool, world.build_id, golden, deps, primary, multi)
        with pytest.raises(RunMismatch, match="multilingual"):
            await execute(pool, rid, golden, deps, body=ML_CONFIG, verifier=primary)
        async with pool.connection() as conn:  # a run started before #192 stored no identity
            await conn.execute(
                "UPDATE runs SET environment = environment - 'multilingual_verifier' WHERE id = %s",
                (rid,),
            )
        with pytest.raises(
            RunMismatch, match=r"multilingual_verifier \(none recorded; start a new run\)"
        ):
            await execute(
                pool,
                rid,
                golden,
                deps,
                body=ML_CONFIG,
                verifier=primary,
                engine=dataclasses.replace(deps, multilingual_verifier=multi),
            )
        assert await item_status(pool, rid) == {"pending": len(golden.split(Split.DEV))}

    run_async(migrated_db_url, scenario)


def test_cli_setup_builds_llm_multilingual_verifier_on_the_cached_client(
    migrated_db_url: str,
) -> None:
    async def scenario(pool: Pool) -> None:
        body = {
            **CONFIG,
            "verify": {"kind": "fake", "multilingual": {"kind": "llm", "model": "fake-model"}},
        }
        deps, _verifier, close = cli_runs._answer_setup(
            pool, Settings(llm_provider="fake"), body, FakeEmbedder(), "variance:t:0"
        )
        await close()
        multi = deps.multilingual_verifier
        assert isinstance(multi, LlmVerifier)
        assert multi._llm is deps.llm  # shared replay cache, namespace and call accounting

    run_async(migrated_db_url, scenario)


class FailingAfterLLM(FakeLLMClient):
    """Behaves like the fake, then raises a non-retryable error from call ``ok + 1`` on."""

    def __init__(self, ok: int) -> None:
        super().__init__()
        self.ok = ok

    async def stream(self, messages: list[Message], model: str, **kw: Any) -> AsyncGenerator[Delta]:
        if self.calls >= self.ok:
            self.calls += 1
            raise LLMBadRequestError("injected")
        async for d in super().stream(messages, model, **kw):
            yield d


def test_variance_excludes_an_incomplete_repeat_from_the_summary(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    from evidencerag.services import variance

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        # repeat 0 is calls 1-4; repeat 1 gets 2 answers, then 2 failures
        base = make_engine(pool, FailingAfterLLM(ok=6))
        base_llm = base.llm
        assert isinstance(base_llm, CachedLLMClient)

        def setup(suffix: str) -> tuple[EngineDeps, Any]:
            llm = base_llm.with_namespace_suffix(suffix)
            deps = EngineDeps(pool=pool, query_embedder=FakeEmbedder(), llm=llm)
            return deps, verifier_for(deps)

        out = await variance.run_variance(
            pool,
            repeats=3,
            sample=4,
            seed=5,
            tag="t",
            build_id=world.build_id,
            config_body=CONFIG,
            config_name="v",
            golden=golden,
            split=Split.DEV,
            git_commit=COMMIT,
            embedder=FakeEmbedder(),
            setup=setup,
            verify_timeout_s=120.0,
        )
        assert out.statuses == ("completed", "incomplete")
        assert out.incomplete_run_id == out.run_ids[1]
        assert out.summary and all(s.n == 1 for s in out.summary.values())

    run_async(migrated_db_url, scenario)
