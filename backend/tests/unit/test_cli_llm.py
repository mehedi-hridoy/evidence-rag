from pathlib import Path

import pytest
from typer.testing import CliRunner

from evidencerag.interfaces.cli import app
from evidencerag.interfaces.cli_llm import (
    PinnedModel,
    SetupError,
    load_lock,
    matches,
    render_modelfile,
    require_pinned,
    sha256_file,
    verify_download,
)

REPO = Path(__file__).resolve().parents[3]


def test_real_lock_is_complete_and_templates_exist() -> None:
    models = load_lock(REPO / "deploy" / "llm" / "models.lock")
    assert models[0].name == "erag-qwen3.5-4b-q4km" and models[0].bytes == 2740937888
    for m in models:
        require_pinned(m)
        assert "{{NUM_THREAD}}" in (REPO / "deploy/llm" / f"Modelfile.{m.name}").read_text()


def test_tbd_sha_is_refused() -> None:
    m = PinnedModel("n", "r/r", "rev", "f.gguf", 1, "TBD-bakeoff")
    with pytest.raises(SetupError, match="bake-off"):
        require_pinned(m)


def test_verify_and_skip(tmp_path: Path) -> None:
    f = tmp_path / "f.gguf"
    f.write_bytes(b"abc")
    good = PinnedModel("n", "r/r", "rev", "f.gguf", 3, sha256_file(f))
    assert matches(f, good)
    verify_download(f, good)
    with pytest.raises(SetupError, match="sha256"):
        verify_download(f, PinnedModel("n", "r/r", "rev", "f.gguf", 3, "0" * 64))
    with pytest.raises(SetupError, match="bytes"):
        verify_download(f, PinnedModel("n", "r/r", "rev", "f.gguf", 4, good.sha256))
    assert not matches(f, PinnedModel("n", "r/r", "rev", "f.gguf", 3, "0" * 64))


def test_render_modelfile() -> None:
    assert "num_thread 4\n" in render_modelfile("PARAMETER num_thread {{NUM_THREAD}}\n", 4)


def test_setup_refuses_tbd_lock_before_any_work(tmp_path: Path) -> None:
    lock = tmp_path / "models.lock"
    lock.write_text(
        '[[model]]\nname="x"\nhf_repo="a/b"\nrevision="r"\nfile="x.gguf"\nbytes=1\n'
        'sha256="TBD-bakeoff"\n'
    )
    r = CliRunner().invoke(
        app, ["llm", "setup", "--lock", str(lock), "--models-dir", str(tmp_path / "m")]
    )
    assert r.exit_code == 1 and "TBD-bakeoff" in r.output


def test_physical_cores_demands_num_thread_without_lscpu_or_in_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import evidencerag.interfaces.cli_llm as mod

    monkeypatch.setattr(mod, "in_container", lambda: True)
    with pytest.raises(SetupError, match="--num-thread"):
        mod.physical_cores()

    def no_lscpu(*a: object, **k: object) -> None:
        raise FileNotFoundError("lscpu")

    monkeypatch.setattr(mod, "in_container", lambda: False)
    monkeypatch.setattr(mod.subprocess, "run", no_lscpu)
    with pytest.raises(SetupError, match="--num-thread"):
        mod.physical_cores()
