"""WB-1: resumable retrieval-only run executor (ADR-0028 §5-6), against real Postgres."""

from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenSet, load_golden
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.core.evaluation.split import Split
from evidencerag.domain.pipeline import normalized_config_hash
from evidencerag.services import runs
from evidencerag.services.errors import InvalidPipelineConfig, RunBusy, RunMismatch

pytestmark = pytest.mark.integration

CONFIG: dict[str, Any] = {"retrieval_k": 4, "budget_tokens": 3}
COMMIT = "abc123"


class Crash(BaseException):  # not an Exception: simulates the process being killed
    pass


class FlakyEmbedder(FakeEmbedder):
    """Crashes on the n-th call (1-based) and raises ValueError for ``bad_text``."""

    def __init__(self, crash_on: int | None = None, bad_text: str | None = None) -> None:
        super().__init__()
        self.crash_on = crash_on
        self.bad_text = bad_text
        self.seen = 0

    async def embed(self, kind: EmbedKind, texts: list[str]) -> list[Vector]:  # type: ignore[override]
        self.seen += 1
        if self.crash_on == self.seen:
            raise Crash
        if self.bad_text is not None and self.bad_text in texts:
            raise ValueError("model exploded")
        return await super().embed(kind, texts)


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 6)]
    rows.append(question("fa-900", "what is the airspeed of a swallow?", "unanswerable"))
    return load_golden(write_golden(tmp_path, rows))


def dev_ids(golden: GoldenSet) -> list[str]:
    return sorted(q.id for q in golden.split(Split.DEV))


async def counts(pool: Pool, run_id: UUID) -> dict[str, int]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "SELECT status, count(*) FROM run_items WHERE run_id = %s GROUP BY status", (run_id,)
        )
        out = {r[0]: int(r[1]) for r in await cur.fetchall()}
        cur = await conn.execute("SELECT count(*) FROM traces")
        row = await cur.fetchone()
        assert row is not None
        out["traces"] = int(row[0])
    return out


async def start(pool: Pool, build_id: UUID, golden: GoldenSet, commit: str = COMMIT) -> UUID:
    return await runs.start_run(
        pool,
        build_id=build_id,
        config_body=CONFIG,
        golden=golden,
        split=Split.DEV,
        git_commit=commit,
    )


async def execute(
    pool: Pool, run_id: UUID, golden: GoldenSet, embedder: FakeEmbedder, **kw: Any
) -> runs.RunOutcome:
    return await runs.execute_run(
        pool,
        run_id=run_id,
        config_body=CONFIG,
        golden=golden,
        embedder=embedder,
        git_commit=kw.pop("git_commit", COMMIT),
        **kw,
    )


def test_run_gives_one_trace_per_question_and_records_provenance(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        out = await execute(pool, rid, golden, FakeEmbedder())
        expected = dev_ids(golden)
        assert len(expected) == 4  # 3 of 5 direct (6n+5)//10 and the single unanswerable
        assert (out.status, out.done, out.failed, out.unfinished) == ("completed", 4, 0, 0)
        async with pool.connection() as conn:
            run = await repo.get_run(conn, rid)
            assert run is not None
            assert (run.dataset, run.dataset_version, run.split) == ("fa", "v1", "dev")
            assert run.git_commit == COMMIT and run.status == "completed"
            assert run.config_hash == normalized_config_hash(CONFIG)[1]
            items = await repo.done_items(conn, rid)
            assert [q for q, _ in items] == expected
            for _q, tid in items:
                t = await repo.get_trace(conn, tid)
                assert t is not None and t.vector is not None and t.context is not None
                assert t.origin == "eval" and t.config_hash == run.config_hash
                assert [h.rank for h in t.vector.hits] == [1, 2, 3, 4]  # k=4 of 6 chunks
                # 1 token per chunk, budget 3: the first three hits, in rank order
                assert t.context.chunks == tuple(h.chunk for h in t.vector.hits[:3])
                assert t.context.tokens == 3

    run_async(migrated_db_url, scenario)


def test_per_question_error_is_recorded_and_retry_failed_completes(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        victim = next(q for q in golden.split(Split.DEV) if q.answerable)
        rid = await start(pool, world.build_id, golden)
        out = await execute(pool, rid, golden, FlakyEmbedder(bad_text=victim.text))
        assert (out.status, out.done, out.failed, out.unfinished) == ("incomplete", 3, 1, 1)
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT question_id, error FROM run_items WHERE run_id = %s AND status = 'failed'",
                (rid,),
            )
            assert await cur.fetchall() == [(victim.id, "ValueError: model exploded")]
        # a plain resume leaves failed items alone; --retry-failed redoes them
        again = await execute(pool, rid, golden, FakeEmbedder())
        assert (again.done, again.failed, again.status) == (0, 0, "incomplete")
        fixed = await execute(pool, rid, golden, FakeEmbedder(), retry_failed=True)
        assert (fixed.done, fixed.status) == (1, "completed")
        c = await counts(pool, rid)
        assert c == {"done": 4, "traces": 4}

    run_async(migrated_db_url, scenario)


def test_kill_midway_then_resume_never_duplicates(migrated_db_url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        with pytest.raises(Crash):
            await execute(pool, rid, golden, FlakyEmbedder(crash_on=3))  # items 1, 2 done
        assert await counts(pool, rid) == {"done": 2, "pending": 2, "traces": 2}
        async with pool.connection() as conn:
            before = await repo.done_items(conn, rid)
            run = await repo.get_run(conn, rid)
            assert run is not None and run.status == "running"

        out = await execute(pool, rid, golden, FakeEmbedder())  # the dead runner's lock is gone
        assert (out.done, out.status) == (2, "completed")
        assert await counts(pool, rid) == {"done": 4, "traces": 4}
        async with pool.connection() as conn:
            after = await repo.done_items(conn, rid)
            assert [x for x in after if x in before] == before  # kept as is
            assert [q for q, _ in after] == dev_ids(golden)

        again = await execute(pool, rid, golden, FakeEmbedder())  # resuming a finished run
        assert (again.done, again.status) == (0, "completed")
        assert (await counts(pool, rid))["traces"] == 4

    run_async(migrated_db_url, scenario)


def test_same_config_twice_gives_identical_traces_ignoring_timings(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    """Core of gate #51 (EVAL-13): equal det_hash per question; timings may differ."""

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        runs_: list[list[tuple[str, str, dict[str, Any]]]] = []
        for _ in range(2):
            rid = await start(pool, world.build_id, golden)
            await execute(pool, rid, golden, FakeEmbedder())
            async with pool.connection() as conn:
                cur = await conn.execute(
                    "SELECT i.question_id, t.det_hash, t.stages FROM run_items i"
                    " JOIN traces t ON t.id = i.trace_id WHERE i.run_id = %s"
                    " ORDER BY i.question_id",
                    (rid,),
                )
                runs_.append([(r[0], r[1], r[2]) for r in await cur.fetchall()])
        first, second = runs_
        assert [r[:2] for r in first] == [r[:2] for r in second]
        assert len(first) == 4
        for _, _, stages in first + second:
            assert "ms" in stages["vector"]  # timings are recorded, but not part of det_hash
        # distinct questions give distinct traces (the hash is not trivially constant)
        assert len({h for _, h, _ in first}) == 4

    run_async(migrated_db_url, scenario)


def test_resume_refuses_different_code_config_or_dataset(
    migrated_db_url: str, golden: GoldenSet, tmp_path: Path
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        with pytest.raises(RunMismatch, match="git_commit"):
            await execute(pool, rid, golden, FakeEmbedder(), git_commit="other-dirty")
        other = {"retrieval_k": 5, "budget_tokens": 3}
        with pytest.raises(RunMismatch, match="config_hash"):
            await runs.execute_run(
                pool,
                run_id=rid,
                config_body=other,
                golden=golden,
                embedder=FakeEmbedder(),
                git_commit=COMMIT,
            )
        v2 = GoldenSet(dataset="fa", version="v2", questions=golden.questions)
        with pytest.raises(RunMismatch, match="dataset_version"):
            await execute(pool, rid, v2, FakeEmbedder())
        assert (await counts(pool, rid)).get("done", 0) == 0

    run_async(migrated_db_url, scenario)


def test_second_runner_is_refused_while_the_first_holds_the_run(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        async with pool.connection() as holder:
            assert await repo.try_lock_run(holder, rid)
            with pytest.raises(RunBusy):
                await execute(pool, rid, golden, FakeEmbedder())
            await repo.unlock_all(holder)
        assert (await execute(pool, rid, golden, FakeEmbedder())).status == "completed"

    run_async(migrated_db_url, scenario)


def test_database_refuses_shared_traces_and_reopening_done_items(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())

    run_async(migrated_db_url, scenario)
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT question_id, trace_id FROM run_items ORDER BY question_id LIMIT 2"
        ).fetchall()
        (q1, t1), _ = rows
        # a pending item of another run may not point at an already attached trace
        conn.execute(
            "INSERT INTO runs (id, build_id, config_hash, dataset, dataset_version, split,"
            " git_commit) SELECT uuidv7(), build_id, config_hash, dataset, dataset_version,"
            " split, git_commit FROM runs LIMIT 1"
        )
        conn.execute(
            "INSERT INTO run_items (run_id, question_id)"
            " SELECT id, 'x' FROM runs ORDER BY id DESC LIMIT 1"
        )
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute("UPDATE run_items SET trace_id = %s WHERE question_id = 'x'", (t1,))
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute("UPDATE run_items SET status = 'pending' WHERE question_id = %s", (q1,))


def test_start_run_rejects_unready_or_unknown_build_and_bad_config(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    from evidencerag.services.errors import BuildNotFound

    async def scenario(pool: Pool) -> None:
        with pytest.raises(BuildNotFound):
            await start(pool, UUID(int=1), golden)
        world = await make_world(pool)
        with pytest.raises(InvalidPipelineConfig):
            await runs.start_run(
                pool,
                build_id=world.build_id,
                config_body={"retrieval_k": 0, "budget_tokens": 1},
                golden=golden,
                split=Split.DEV,
                git_commit=COMMIT,
            )

    run_async(migrated_db_url, scenario)
