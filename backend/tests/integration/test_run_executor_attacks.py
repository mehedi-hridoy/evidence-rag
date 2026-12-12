"""Break-it tests for WB-1/WB-2: concurrency, crashes, hostile golden files, DB guards."""

import asyncio
import math
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
import pytest
from run_fixtures import make_world, question, run_async, write_golden

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.golden import GoldenFormatError, GoldenSet, load_golden
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.core.evaluation.split import Split
from evidencerag.services import metrics, runs
from evidencerag.services.errors import InvalidPipelineConfig, RunBusy

pytestmark = pytest.mark.integration

CONFIG: dict[str, Any] = {"retrieval_k": 4, "budget_tokens": 3}
COMMIT = "abc123"
ADVISORY = (
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'"
    " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)


class Crash(BaseException):
    pass


class GatedEmbedder(FakeEmbedder):
    """Blocks inside the first embed call until released; optional hook per call."""

    def __init__(
        self, *, crash: bool = False, error: Exception | None = None, bad_text: str | None = None
    ) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.gate = True
        self.crash = crash
        self.error = error
        self.bad_text = bad_text

    async def embed(self, kind: EmbedKind, texts: list[str]) -> list[Vector]:  # type: ignore[override]
        if self.bad_text is not None and self.bad_text in texts:
            assert self.error is not None
            raise self.error
        if self.gate:
            self.gate = False
            self.entered.set()
            await self.release.wait()
            if self.crash:
                raise Crash
        return await super().embed(kind, texts)


@pytest.fixture
def golden(tmp_path: Path) -> GoldenSet:
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 6)]
    rows.append(question("fa-900", "what is the airspeed of a swallow?", "unanswerable"))
    return load_golden(write_golden(tmp_path, rows))


async def start(pool: Pool, build_id: UUID, golden: GoldenSet) -> UUID:
    return await runs.start_run(
        pool,
        build_id=build_id,
        config_body=CONFIG,
        golden=golden,
        split=Split.DEV,
        git_commit=COMMIT,
    )


async def execute(pool: Pool, rid: UUID, golden: GoldenSet, emb: FakeEmbedder, **kw: Any):  # noqa: ANN201
    return await runs.execute_run(
        pool, run_id=rid, config_body=CONFIG, golden=golden, embedder=emb, git_commit=COMMIT, **kw
    )


async def scalar(pool: Pool, sql: str, *args: Any) -> Any:
    async with pool.connection() as conn:
        cur = await conn.execute(sql, args)  # type: ignore[arg-type]
        row = await cur.fetchone()
        assert row is not None
        return row[0]


# ---------------------------------------------------------------- concurrency


def test_concurrent_runner_is_refused_and_first_finishes_without_duplicates(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        first = GatedEmbedder()
        task = asyncio.create_task(execute(pool, rid, golden, first))
        await asyncio.wait_for(first.entered.wait(), 30)
        with pytest.raises(RunBusy):
            await execute(pool, rid, golden, FakeEmbedder())
        first.release.set()
        out = await task
        assert (out.status, out.done) == ("completed", 4)
        assert await scalar(pool, "SELECT count(*) FROM traces") == 4
        assert await scalar(pool, ADVISORY) == 0

    run_async(migrated_db_url, scenario)


def test_five_simultaneous_runners_never_duplicate_a_trace(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    class Yielding(FakeEmbedder):
        async def embed(self, kind: EmbedKind, texts: list[str]) -> list[Vector]:  # type: ignore[override]
            for _ in range(3):
                await asyncio.sleep(0)
            return await super().embed(kind, texts)

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        results = await asyncio.gather(
            *(execute(pool, rid, golden, Yielding()) for _ in range(5)), return_exceptions=True
        )
        errors = [r for r in results if isinstance(r, BaseException)]
        assert all(isinstance(e, RunBusy) for e in errors), errors
        assert await scalar(pool, "SELECT count(*) FROM traces") == 4
        assert await scalar(pool, "SELECT count(*) FROM run_items WHERE status='done'") == 4
        assert await scalar(pool, ADVISORY) == 0

    run_async(migrated_db_url, scenario)


def test_two_metric_computations_at_once_write_each_value_once(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())
        a, b = await asyncio.gather(
            metrics.compute_run_metrics(pool, run_id=rid, golden=golden),
            metrics.compute_run_metrics(pool, run_id=rid, golden=golden),
        )
        per_trace = len(metrics.metric_specs())
        assert a.written + b.written == 4 * per_trace
        assert a.existing + b.existing == 4 * per_trace
        assert await scalar(pool, "SELECT count(*) FROM metric_values") == 4 * per_trace

    run_async(migrated_db_url, scenario)


def test_metrics_while_run_is_executing_scores_only_finished_items(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        emb = GatedEmbedder()
        task = asyncio.create_task(execute(pool, rid, golden, emb))
        await asyncio.wait_for(emb.entered.wait(), 30)
        mid = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert mid.traces == 0 and mid.written == 0
        emb.release.set()
        await task
        end = await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        assert end.traces == 4

    run_async(migrated_db_url, scenario)


# ------------------------------------------------------- crashes and cancellation


def test_crash_leaves_no_advisory_lock_and_run_resumable(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        emb = GatedEmbedder(crash=True)
        emb.release.set()
        with pytest.raises(Crash):
            await execute(pool, rid, golden, emb)
        assert await scalar(pool, ADVISORY) == 0
        assert await scalar(pool, "SELECT status FROM runs WHERE id = %s", rid) == "running"
        out = await execute(pool, rid, golden, FakeEmbedder())
        assert (out.status, out.done) == ("completed", 4)

    run_async(migrated_db_url, scenario)


def test_cancellation_mid_item_releases_lock_and_connection_is_clean(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        emb = GatedEmbedder()
        task = asyncio.create_task(execute(pool, rid, golden, emb))
        await asyncio.wait_for(emb.entered.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await scalar(pool, ADVISORY) == 0
        assert await scalar(pool, "SELECT count(*) FROM traces") == 0
        assert await scalar(pool, "SELECT status FROM runs WHERE id = %s", rid) == "running"
        # every pooled connection is usable and not stuck in a transaction
        assert (
            await scalar(
                pool,
                "SELECT count(*) FROM pg_stat_activity WHERE state ="
                " 'idle in transaction' AND datname = current_database()",
            )
            == 0
        )
        out = await execute(pool, rid, golden, FakeEmbedder())
        assert (out.status, out.done) == ("completed", 4)

    run_async(migrated_db_url, scenario)


def test_crash_between_trace_insert_and_item_done_leaves_no_orphan_trace(
    migrated_db_url: str, golden: GoldenSet, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = repo.insert_trace
    calls = {"n": 0}

    async def insert_then_die(conn: Any, trace: Any) -> Any:
        calls["n"] += 1
        tid = await real(conn, trace)
        if calls["n"] == 2:
            raise Crash
        return tid

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        monkeypatch.setattr(repo, "insert_trace", insert_then_die)
        with pytest.raises(Crash):
            await execute(pool, rid, golden, FakeEmbedder())
        monkeypatch.setattr(repo, "insert_trace", real)
        assert await scalar(pool, "SELECT count(*) FROM traces") == 1  # only the finished item
        assert await scalar(pool, "SELECT count(*) FROM run_items WHERE status='done'") == 1
        assert await scalar(pool, ADVISORY) == 0
        out = await execute(pool, rid, golden, FakeEmbedder())
        assert (out.status, out.done, out.unfinished) == ("completed", 3, 0)
        assert await scalar(pool, "SELECT count(*) FROM traces") == 4

    run_async(migrated_db_url, scenario)


def test_complete_item_on_already_done_item_rolls_back_its_trace(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())
        async with pool.connection() as conn:
            [(q, tid), *_] = await repo.done_items(conn, rid)
            trace = await repo.get_trace(conn, tid)
            assert trace is not None
            with pytest.raises(LookupError):
                await repo.complete_item(conn, rid, q, trace)
        assert await scalar(pool, "SELECT count(*) FROM traces") == 4

    run_async(migrated_db_url, scenario)


def test_error_message_with_lone_surrogate_is_recorded_not_fatal(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        victim = next(q for q in golden.split(Split.DEV) if q.answerable)
        rid = await start(pool, world.build_id, golden)
        emb = GatedEmbedder(error=ValueError("bad \ud800 char"), bad_text=victim.text)
        emb.gate = False
        out = await execute(pool, rid, golden, emb)
        assert (out.done, out.failed) == (3, 1)

    run_async(migrated_db_url, scenario)


def test_question_text_with_nul_fails_only_that_item(migrated_db_url: str, tmp_path: Path) -> None:
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 6)]
    rows[0]["question"] = "nul \x00 inside"
    rows.append(question("fa-900", "what is the airspeed of a swallow?", "unanswerable"))
    g = load_golden(write_golden(tmp_path, rows))

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, g)
        out = await execute(pool, rid, g, FakeEmbedder())
        assert out.done + out.failed == 4

    run_async(migrated_db_url, scenario)


# ------------------------------------------------------------------ golden files


def _golden_file(tmp_path: Path, raw: str | bytes) -> Path:
    path = tmp_path / "fa" / "v1.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
    return path


def _row(**over: Any) -> str:
    import json

    return json.dumps({**question("fa-001", "q?"), **over}, ensure_ascii=False)


@pytest.mark.parametrize("field", ["answerable", "paraphrased"])
def test_golden_string_booleans_are_rejected_not_coerced(tmp_path: Path, field: str) -> None:
    path = _golden_file(tmp_path, _row(**{field: "false"}))
    with pytest.raises(GoldenFormatError):
        load_golden(path)


def test_golden_integer_id_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(_golden_file(tmp_path, _row(id=7)))


def test_golden_non_string_question_text_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(_golden_file(tmp_path, _row(question=["a"])))


def test_golden_evidence_as_string_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(_golden_file(tmp_path, _row(evidence="alpha_0001")))


def test_golden_text_with_unicode_line_separator_survives(tmp_path: Path) -> None:
    path = _golden_file(tmp_path, _row(question="a b\x85c\x0cd?"))
    assert load_golden(path).questions[0].text == "a b\x85c\x0cd?"


def test_golden_crlf_and_blank_lines_are_fine(tmp_path: Path) -> None:
    raw = _row() + "\r\n\r\n" + _row(id="fa-002") + "\r\n"
    assert len(load_golden(_golden_file(tmp_path, raw)).questions) == 2


@pytest.mark.parametrize("raw", ["", "\n\n  \n", "{not json}\n", "[1,2]\n", "null\n"])
def test_golden_empty_or_malformed_fails_loudly(tmp_path: Path, raw: str) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(_golden_file(tmp_path, raw))


def test_golden_invalid_utf8_fails_with_format_error(tmp_path: Path) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(_golden_file(tmp_path, b'{"id": "\xff\xfe"}\n'))


def test_golden_utf8_bom_is_tolerated(tmp_path: Path) -> None:
    raw = b"\xef\xbb\xbf" + _row().encode()
    assert len(load_golden(_golden_file(tmp_path, raw)).questions) == 1


def test_golden_nan_constant_in_json_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(_golden_file(tmp_path, _row().replace('"paraphrased": false', '"x": NaN')))


def test_golden_duplicate_ids_rejected(tmp_path: Path) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(_golden_file(tmp_path, _row() + "\n" + _row()))


def test_start_run_on_split_with_no_questions_is_rejected(
    migrated_db_url: str, tmp_path: Path
) -> None:
    g = load_golden(write_golden(tmp_path, [question("fa-001", "only one?")]))

    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        for split in Split:
            if not g.split(split):
                with pytest.raises(InvalidPipelineConfig):
                    await runs.start_run(
                        pool,
                        build_id=world.build_id,
                        config_body=CONFIG,
                        golden=g,
                        split=split,
                        git_commit=COMMIT,
                    )
        assert await scalar(pool, "SELECT count(*) FROM runs") == 0

    run_async(migrated_db_url, scenario)


# ------------------------------------------------------------------ metrics


def test_backfill_with_nothing_to_do_and_empty_run_id_list(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        assert await metrics.backfill_metrics(pool, golden_sets=[golden]) == ([], [])
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)  # zero traces
        assert await metrics.backfill_metrics(pool, golden_sets=[golden], run_ids=[]) == ([], [])
        outs, unmatched = await metrics.backfill_metrics(pool, golden_sets=[golden])
        assert unmatched == [] and [(o.traces, o.written) for o in outs] == [(0, 0)]
        outs, unmatched = await metrics.backfill_metrics(pool, golden_sets=[])
        assert outs == [] and unmatched == [rid]
        assert await scalar(pool, "SELECT count(*) FROM metric_values") == 0

    run_async(migrated_db_url, scenario)


def test_metric_values_are_finite_or_null_and_unanswerable_is_null(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())
        await metrics.compute_run_metrics(pool, run_id=rid, golden=golden)
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT m.metric, m.value, r.question_id FROM metric_values m"
                " JOIN run_items r ON r.trace_id = m.trace_id"
            )
            rows = await cur.fetchall()
        assert rows
        for metric, value, qid in rows:
            if value is not None:
                assert math.isfinite(value) and 0.0 <= value <= 1.0, (metric, value)
            if qid == "fa-900" and metric != "budget_fill":
                assert value is None

    run_async(migrated_db_url, scenario)


def test_params_hash_is_stable_across_key_order_and_float_spelling(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())
        async with pool.connection() as conn:
            [(_, tid), *_] = await repo.done_items(conn, rid)
            kw = {"trace_id": tid, "metric": "m", "metric_version": 1, "value": 1.0}
            assert await repo.put_metric_value(conn, params={"b": 1.0, "a": 0.3}, **kw)
            assert not await repo.put_metric_value(conn, params={"a": 0.3, "b": 1}, **kw)
            assert not await repo.put_metric_value(conn, params={"a": 0.30, "b": -0.0 + 1}, **kw)
            assert await repo.put_metric_value(conn, params={"a": 0.1 + 0.2, "b": 1}, **kw)
            with pytest.raises(ValueError):
                await repo.put_metric_value(conn, params={"a": float("nan")}, **kw)

    run_async(migrated_db_url, scenario)


def test_metric_with_nan_value_is_not_stored_as_a_number(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())
        async with pool.connection() as conn:
            [(_, tid), *_] = await repo.done_items(conn, rid)
            for bad in (float("nan"), float("inf")):
                with pytest.raises((ValueError, psycopg.Error)):
                    async with conn.transaction():
                        await repo.put_metric_value(
                            conn,
                            trace_id=tid,
                            metric=f"x{bad}",
                            metric_version=1,
                            params={},
                            value=bad,
                        )

    run_async(migrated_db_url, scenario)


# ------------------------------------------------------------------ DB guards


def _prepare_done_run(url: str, golden: GoldenSet) -> None:
    async def scenario(pool: Pool) -> None:
        world = await make_world(pool)
        rid = await start(pool, world.build_id, golden)
        await execute(pool, rid, golden, FakeEmbedder())

    run_async(url, scenario)


def test_done_item_cannot_be_deleted(migrated_db_url: str, golden: GoldenSet) -> None:
    _prepare_done_run(migrated_db_url, golden)
    with psycopg.connect(migrated_db_url, autocommit=True) as conn, pytest.raises(psycopg.Error):
        conn.execute("DELETE FROM run_items WHERE status = 'done'")


def test_done_item_cannot_be_moved_to_another_question_or_run(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    _prepare_done_run(migrated_db_url, golden)
    with psycopg.connect(migrated_db_url, autocommit=True) as conn, pytest.raises(psycopg.Error):
        conn.execute("UPDATE run_items SET question_id = 'moved' WHERE question_id = 'fa-900'")


def test_done_item_can_still_have_other_columns_touched_only_without_changing_status_or_trace(
    migrated_db_url: str, golden: GoldenSet
) -> None:
    _prepare_done_run(migrated_db_url, golden)
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conn.execute("UPDATE run_items SET error = 'x' WHERE status = 'done'")  # allowed
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute("UPDATE run_items SET status = 'failed' WHERE status = 'done'")
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute(
                "UPDATE run_items SET trace_id = NULL, status = 'done' WHERE status='done'"
            )


def test_trace_of_a_done_item_cannot_be_deleted(migrated_db_url: str, golden: GoldenSet) -> None:
    _prepare_done_run(migrated_db_url, golden)
    with (
        psycopg.connect(migrated_db_url, autocommit=True) as conn,
        pytest.raises(psycopg.errors.RestrictViolation),
    ):
        conn.execute("DELETE FROM traces")
