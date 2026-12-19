"""Review follow-ups for WB-1/WB-2: config storage, embedder/build/split guards, locks."""

import subprocess
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.git import current_commit
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage import pipeline_configs
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.evaluation.split import Split
from evidencerag.domain.pipeline import normalized_config_hash
from evidencerag.services import metrics, runs
from evidencerag.services.errors import RunMismatch

pytestmark = pytest.mark.integration

CONFIG: dict[str, Any] = {"retrieval_k": 4, "budget_tokens": 3}
ADVISORY = (
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'"
    " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)


class Crash(BaseException):
    pass


class OtherModel(FakeEmbedder):
    model_id = "other-model"


class CrashingEmbedder(FakeEmbedder):
    async def embed(self, kind: Any, texts: Any) -> Any:
        raise Crash


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 6)]
    return load_golden(write_golden(tmp_path, rows))


async def start(pool: Pool, build_id: UUID, golden: GoldenSet) -> UUID:
    return await runs.start_run(
        pool,
        build_id=build_id,
        config_body=CONFIG,
        golden=golden,
        split=Split.DEV,
        git_commit="c",
        config_name="named",
    )


async def execute(pool: Pool, rid: UUID, golden: GoldenSet, emb: FakeEmbedder, **kw: Any) -> Any:
    return await runs.execute_run(
        pool, run_id=rid, config_body=CONFIG, golden=golden, embedder=emb, git_commit="c", **kw
    )


def locks(url: str) -> int:
    with psycopg.connect(url) as conn:  # a separate connection
        row = conn.execute(ADVISORY).fetchone()
        assert row is not None
        return int(row[0])


def test_run_config_is_stored_and_environment_recorded(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        async with pool.connection() as conn:
            run = await repo.get_run(conn, rid)
            assert run is not None
            stored = await pipeline_configs.get_by_hash(conn, run.config_hash)
            assert (
                stored is not None
                and stored.body == normalized_config_hash(CONFIG)[0]
                and stored.name == "named"
            )
            assert run.config_hash == normalized_config_hash(CONFIG)[1]
            assert run.environment["golden_sha256"] == golden.sha256
            assert {"python", "numpy", "psycopg"} <= set(run.environment)

    run_async(migrated_db_url, scenario)


def test_wrong_embedder_is_refused_before_any_item(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        with pytest.raises(RunMismatch, match="Embedder"):
            await execute(pool, rid, golden, OtherModel())
        async with pool.connection() as conn:
            assert await repo.count_unfinished(conn, rid) == 3  # untouched, all pending

    run_async(migrated_db_url, scenario)


def test_resume_refuses_other_build_split_or_golden_contents(
    migrated_db_url: str, golden: GoldenSet, tmp_path: Path
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        with pytest.raises(RunMismatch, match="build_id"):
            await execute(pool, rid, golden, FakeEmbedder(), build_id=UUID(int=5))
        with pytest.raises(RunMismatch, match="split"):
            await execute(pool, rid, golden, FakeEmbedder(), split=Split.TEST)
        edited = GoldenSet(
            dataset=golden.dataset, version=golden.version, questions=golden.questions, sha256="x"
        )
        with pytest.raises(RunMismatch, match="golden file"):
            await execute(pool, rid, edited, FakeEmbedder())
        with pytest.raises(RunMismatch, match="golden file"):
            await metrics.compute_run_metrics(pool, run_id=rid, golden=edited)
        ok = await execute(
            pool, rid, golden, FakeEmbedder(), build_id=world.build_id, split=Split.DEV
        )
        assert ok.status == "completed"

    run_async(migrated_db_url, scenario)


def test_resume_refuses_other_tokenizer_version(
    migrated_db_url: str, golden: GoldenSet, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        monkeypatch.setattr("evidencerag.services.runs.TOKENIZER_VERSION", 99)
        with pytest.raises(RunMismatch, match="tokenizer_version"):
            await execute(pool, rid, golden, FakeEmbedder())

    run_async(migrated_db_url, scenario)


def test_completed_run_with_nothing_to_do_is_left_untouched(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())
        async with pool.connection() as conn:
            before = await conn.execute("SELECT finished_at FROM runs WHERE id = %s", (rid,))
            t0 = (await before.fetchone() or [None])[0]
        await execute(pool, rid, golden, FakeEmbedder())
        async with pool.connection() as conn:
            after = await conn.execute("SELECT finished_at FROM runs WHERE id = %s", (rid,))
            assert (await after.fetchone() or [None])[0] == t0 is not None

    run_async(migrated_db_url, scenario)


def test_no_advisory_lock_leaks_after_normal_run_and_after_crash(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        with pytest.raises(Crash):
            await execute(pool, rid, golden, CrashingEmbedder())
        assert locks(migrated_db_url) == 0
        await execute(pool, rid, golden, FakeEmbedder())
        assert locks(migrated_db_url) == 0

    run_async(migrated_db_url, scenario)


def test_metric_check_constraint_rejects_nan_and_infinity(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())

    run_async(migrated_db_url, scenario)
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        row = conn.execute("SELECT trace_id FROM run_items LIMIT 1").fetchone()
        assert row is not None
        for bad in ("'NaN'", "'Infinity'"):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "INSERT INTO metric_values (trace_id, metric, metric_version, params_hash,"
                    f" params, value) VALUES (%s, 'm', 1, 'h', '{{}}', {bad}::float8)",
                    (row[0],),
                )


def test_backfill_continues_past_a_failing_run(
    migrated_db_url: str, golden: GoldenSet, tmp_path: Path
) -> None:
    from evidencerag.services.metrics import BackfillFailed

    bad_rows = [
        question(f"fa-{i:03d}", f"q{i}", evidence=[("a.md", "absent text")])
        for i in (1, 2, 3, 4, 5)
    ]
    bad = load_golden(write_golden(tmp_path / "other", bad_rows, dataset="zz"))

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        good_run = await start(pool, world.build_id, golden)
        await execute(pool, good_run, golden, FakeEmbedder())
        bad_run = await runs.start_run(
            pool,
            build_id=world.build_id,
            config_body=CONFIG,
            golden=bad,
            split=Split.DEV,
            git_commit="c",
        )
        await runs.execute_run(
            pool,
            run_id=bad_run,
            config_body=CONFIG,
            golden=bad,
            embedder=FakeEmbedder(),
            git_commit="c",
        )
        with pytest.raises(BackfillFailed) as err:
            await metrics.backfill_metrics(pool, golden_sets=[bad, golden])
        assert list(err.value.failures) == [bad_run]
        assert [o.run_id for o in err.value.outcomes] == [good_run]
        with pytest.raises(Exception, match="not found"):
            await metrics.backfill_metrics(pool, golden_sets=[golden], run_ids=[UUID(int=9)])

    run_async(migrated_db_url, scenario)


def test_dirty_commit_changes_with_the_diff(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (tmp_path / "f.txt").write_text("a")
    git("add", ".")
    git("commit", "-qm", "x")
    clean = current_commit(tmp_path)
    assert len(clean) == 40
    (tmp_path / "f.txt").write_text("b")
    d1 = current_commit(tmp_path)
    (tmp_path / "f.txt").write_text("c")
    d2 = current_commit(tmp_path)
    assert d1.startswith(clean + "-dirty-") and d2.startswith(clean + "-dirty-") and d1 != d2
    (tmp_path / "f.txt").write_text("b")
    assert current_commit(tmp_path) == d1
