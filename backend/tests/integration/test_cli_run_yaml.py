"""PLT-2: `run --config file.yaml` end to end through the CLI, and clean golden errors."""

from pathlib import Path

import psycopg
import pytest
from run_fixtures import make_world, question, run_async, write_golden
from typer.testing import CliRunner

from evidencerag.domain.pipeline import normalized_config_hash
from evidencerag.interfaces import cli

pytestmark = pytest.mark.integration

runner = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"})


@pytest.fixture(autouse=True)
def cli_env(migrated_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", migrated_db_url)
    monkeypatch.setenv("EVIDENCERAG_EMBEDDER", "fake")


def _rows(url: str, query: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(query).fetchall()  # type: ignore[call-overload,no-any-return]


def _golden(tmp_path: Path) -> Path:
    rows = [question(f"fa-{i:03d}", f"how does thing {i} work?") for i in range(1, 6)]
    return write_golden(tmp_path, rows)


def test_run_with_yaml_stores_config_and_is_idempotent(
    tmp_path: Path, migrated_db_url: str
) -> None:
    world = run_async(migrated_db_url, make_world)
    golden = _golden(tmp_path)
    a = tmp_path / "a.yaml"
    a.write_text("name: yml\nretrieval_k: 4\nbudget_tokens: 3\n")
    b = tmp_path / "b.yaml"  # same config: other order, comments, defaults spelled out
    b.write_text("# x\nbudget_tokens: 3\nname: yml\ntemperature: 0\nretrieval_k: 4\n")
    args = ["run", "--golden", str(golden), "--build", str(world.build_id), "--config"]

    first = runner.invoke(cli.app, [*args, str(a)])
    second = runner.invoke(cli.app, [*args, str(b)])

    assert first.exit_code == 0 and "completed" in first.output, first.output
    assert second.exit_code == 0, second.output
    expected = normalized_config_hash({"retrieval_k": 4, "budget_tokens": 3})[1]
    assert _rows(migrated_db_url, "SELECT name, config_hash FROM pipeline_configs") == [
        ("yml", expected)
    ]
    hashes = _rows(migrated_db_url, "SELECT DISTINCT config_hash FROM runs")
    assert hashes == [(expected,)]
    assert _rows(migrated_db_url, "SELECT count(*) FROM traces")[0][0] >= 1


def test_run_accepts_stored_config_name(tmp_path: Path, migrated_db_url: str) -> None:
    world = run_async(migrated_db_url, make_world)
    golden = _golden(tmp_path)
    f = tmp_path / "named.yaml"
    f.write_text("name: stored\nretrieval_k: 3\n")
    args = ["run", "--golden", str(golden), "--build", str(world.build_id), "--config"]
    assert runner.invoke(cli.app, [*args, str(f)]).exit_code == 0

    by_name = runner.invoke(cli.app, [*args, "stored"])

    assert by_name.exit_code == 0, by_name.output
    missing = runner.invoke(cli.app, [*args, "nope"])
    assert missing.exit_code == 1 and "no pipeline config named" in missing.output


def test_bad_yaml_and_bad_golden_are_clean_errors(tmp_path: Path, migrated_db_url: str) -> None:
    world = run_async(migrated_db_url, make_world)
    golden = _golden(tmp_path)
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\nretrieval_k: 1\nretrieval_k: 2\n")
    args = ["run", "--golden", str(golden), "--build", str(world.build_id), "--config"]

    res = runner.invoke(cli.app, [*args, str(bad)])
    assert res.exit_code == 1 and "duplicate key" in res.output
    assert _rows(migrated_db_url, "SELECT count(*) FROM pipeline_configs")[0][0] == 0

    broken = tmp_path / "fa" / "v2.jsonl"
    broken.write_text("{not json\n")
    ok = tmp_path / "ok.yaml"
    ok.write_text("name: ok\n")
    for cmd in (
        ["run", "--golden", str(broken), "--build", str(world.build_id), "--config", str(ok)],
        ["metrics", "00000000-0000-0000-0000-000000000000", "--golden", str(broken)],
        ["metrics-backfill", "--golden", str(broken)],
    ):
        out = runner.invoke(cli.app, cmd)
        assert out.exit_code == 1, out.output
        assert "invalid JSON" in out.output and "Traceback" not in out.output
        assert out.exception is None or isinstance(out.exception, SystemExit)


def test_resume_a_yaml_run_without_config_and_config_mismatch(
    tmp_path: Path, migrated_db_url: str
) -> None:
    world = run_async(migrated_db_url, make_world)
    golden = _golden(tmp_path)
    f = tmp_path / "r.yaml"
    f.write_text("name: r\nretrieval_k: 4\nbudget_tokens: 3\n")
    other = tmp_path / "other.yaml"
    other.write_text("name: r\nretrieval_k: 5\n")
    start = runner.invoke(
        cli.app,
        ["run", "--golden", str(golden), "--build", str(world.build_id), "--config", str(f)],
    )
    assert start.exit_code == 0, start.output
    run_id = str(_rows(migrated_db_url, "SELECT id FROM runs")[0][0])

    resumed = runner.invoke(cli.app, ["run", "--golden", str(golden), "--resume", run_id])
    same = runner.invoke(
        cli.app, ["run", "--golden", str(golden), "--resume", run_id, "--config", str(f)]
    )
    wrong = runner.invoke(
        cli.app, ["run", "--golden", str(golden), "--resume", run_id, "--config", str(other)]
    )

    assert resumed.exit_code == 0 and "completed" in resumed.output, resumed.output
    assert same.exit_code == 0, same.output
    assert wrong.exit_code == 1 and "but run" in wrong.output


def test_name_with_several_versions_is_ambiguous(tmp_path: Path, migrated_db_url: str) -> None:
    world = run_async(migrated_db_url, make_world)
    golden = _golden(tmp_path)
    for k in (3, 4):
        f = tmp_path / f"v{k}.yaml"
        f.write_text(f"name: multi\nretrieval_k: {k}\n")
        runner.invoke(
            cli.app,
            ["run", "--golden", str(golden), "--build", str(world.build_id), "--config", str(f)],
        )

    out = runner.invoke(
        cli.app,
        ["run", "--golden", str(golden), "--build", str(world.build_id), "--config", "multi"],
    )

    assert out.exit_code == 1 and "several versions" in out.output


def test_unavailable_embedder_is_a_clean_error_and_leaves_no_run(
    tmp_path: Path, migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = run_async(migrated_db_url, make_world)
    golden = _golden(tmp_path)
    f = tmp_path / "e.yaml"
    f.write_text("name: e\n")

    def boom(_kind: object, **_options: object) -> None:
        raise RuntimeError("needs the model extra")

    monkeypatch.setattr("evidencerag.interfaces.cli_runs.make_embedder_pair", boom)
    out = runner.invoke(
        cli.app,
        ["run", "--golden", str(golden), "--build", str(world.build_id), "--config", str(f)],
    )

    assert out.exit_code == 1 and "needs the model extra" in out.output
    assert _rows(migrated_db_url, "SELECT count(*) FROM runs")[0][0] == 0
