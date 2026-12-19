"""``evidencerag judge`` refuses to run without a real LLM provider (judges are off in CI)."""

import uuid
from pathlib import Path

import pytest
from typer.testing import CliRunner

from evidencerag.interfaces.cli import app


def test_judge_refuses_the_fake_provider(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("EVIDENCERAG_LLM_PROVIDER", "fake")
    result = CliRunner().invoke(
        app, ["judge", str(uuid.uuid4()), "--model", "m", "--golden", str(tmp_path / "g.jsonl")]
    )
    assert result.exit_code == 1
    assert "EVIDENCERAG_LLM_PROVIDER=openai" in result.output
