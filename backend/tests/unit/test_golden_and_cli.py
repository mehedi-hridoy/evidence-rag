import json
from pathlib import Path

import pytest
from run_fixtures import question, write_golden
from typer.testing import CliRunner

from evidencerag.adapters.golden import GoldenFormatError, load_golden
from evidencerag.core.evaluation.split import Split
from evidencerag.interfaces.cli import app


def test_load_golden_reads_dataset_and_version_from_path(tmp_path: Path) -> None:
    rows = [question("fa-002", "b"), question("fa-001", "a")]
    g = load_golden(write_golden(tmp_path, rows, dataset="corpus-a"))
    assert (g.dataset, g.version) == ("corpus-a", "v1")
    assert [q.id for q in g.questions] == ["fa-001", "fa-002"]
    # split is a function of the whole set: dev + test partition it
    dev, test = g.split(Split.DEV), g.split(Split.TEST)
    assert sorted(q.id for q in dev + test) == ["fa-001", "fa-002"]


@pytest.mark.parametrize(
    "text",
    ["", "not json\n", "[1]\n", json.dumps({"id": "x"}) + "\n"],
)
def test_load_golden_rejects_bad_files(tmp_path: Path, text: str) -> None:
    p = tmp_path / "fa" / "v1.jsonl"
    p.parent.mkdir()
    p.write_text(text)
    with pytest.raises(GoldenFormatError):
        load_golden(p)


def test_load_golden_rejects_duplicate_ids(tmp_path: Path) -> None:
    p = write_golden(tmp_path, [question("fa-001", "a"), question("fa-001", "b")])
    with pytest.raises(GoldenFormatError, match="duplicate"):
        load_golden(p)


def test_cli_test_split_needs_explicit_flag(tmp_path: Path) -> None:
    g = write_golden(tmp_path, [question("fa-001", "a")])
    args = ["run", "--config", "c", "--build", "00000000-0000-0000-0000-000000000000"]
    result = CliRunner(env={"NO_COLOR": "1", "TERM": "dumb", "COLUMNS": "200"}).invoke(
        app, [*args, "--golden", str(g), "--split", "test"]
    )
    assert result.exit_code != 0 and "--allow-test" in result.output


def test_load_golden_provenance_fields_default_and_round_trip(tmp_path: Path) -> None:
    plain = question("fa-001", "a")
    drafted = {
        **question("fa-002", "b"),
        "drafted_by": "agent",
        "edited": True,
        "source_file": "x.md",
    }
    g = load_golden(write_golden(tmp_path, [plain, drafted]))
    first, second = g.questions
    assert (first.drafted_by, first.edited) == ("user", False)
    assert (second.drafted_by, second.edited) == ("agent", True)


@pytest.mark.parametrize("extra", [{"drafted_by": 1}, {"edited": "no"}])
def test_load_golden_rejects_bad_provenance_types(tmp_path: Path, extra: dict[str, object]) -> None:
    with pytest.raises(GoldenFormatError):
        load_golden(write_golden(tmp_path, [{**question("fa-001", "a"), **extra}]))


def test_question_rejects_unknown_drafted_by() -> None:
    import pytest

    from evidencerag.domain.question import Question, QuestionType

    with pytest.raises(ValueError, match="drafted_by"):
        Question(
            id="q1",
            text="t",
            type=QuestionType.UNANSWERABLE,
            paraphrased=False,
            answerable=False,
            reference_answer="",
            evidence=(),
            drafted_by="robot",
        )
