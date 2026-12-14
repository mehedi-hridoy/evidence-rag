"""`evidencerag llm setup`: fetch, verify and register the pinned local models (ADR-0041).

For each ``[[model]]`` in ``deploy/llm/models.lock``: download the GGUF at its pinned revision
unless a file with the right sha256 is already there, refuse anything whose bytes or sha256
differ, write ``Modelfile.<name>`` (``num_thread`` = physical cores) next to it, and run
``ollama create`` inside the runtime container.
"""

import hashlib
import re
import shlex
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import httpx
import typer

_SHA = re.compile(r"[0-9a-f]{64}")
HF_URL = "https://huggingface.co/{repo}/resolve/{revision}/{file}"
DEFAULT_MODELS_DIR = Path.home() / "models" / "evidencerag"
REPO_ROOT = Path(__file__).resolve().parents[4]  # repo root; installed wheels pass --lock


class SetupError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class PinnedModel:
    name: str
    hf_repo: str
    revision: str
    file: str
    bytes: int
    sha256: str


def load_lock(path: Path) -> list[PinnedModel]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return [
        PinnedModel(m["name"], m["hf_repo"], m["revision"], m["file"], int(m["bytes"]), m["sha256"])
        for m in data.get("model", [])
    ]


def require_pinned(model: PinnedModel) -> None:
    if not _SHA.fullmatch(model.sha256):
        raise SetupError(
            f"{model.name}: sha256 is {model.sha256!r}, not a full digest. "
            "Fill it in models.lock (the bake-off, #137, does this) before running setup."
        )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def matches(path: Path, model: PinnedModel) -> bool:
    return (
        path.is_file()
        and path.stat().st_size == model.bytes
        and (sha256_file(path) == model.sha256)
    )


def in_container() -> bool:
    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def physical_cores() -> int:
    """Unique (core, socket) pairs from lscpu; hyperthreads measured worse (ADR-0041).

    Raises ``SetupError`` when the count cannot be trusted (no lscpu, or a container, where
    lscpu reports the host or a cgroup slice): pass ``--num-thread`` instead.
    """
    if in_container():
        raise SetupError("running in a container: pass --num-thread (physical cores of the host)")
    try:
        out = subprocess.run(
            ["lscpu", "-p=core,socket"], capture_output=True, text=True, check=True, timeout=10
        ).stdout
        pairs = {ln for ln in out.splitlines() if ln and not ln.startswith("#")}
        if pairs:
            return len(pairs)
    except (OSError, subprocess.SubprocessError):
        pass
    raise SetupError("lscpu unavailable: pass --num-thread (physical cores)")


def render_modelfile(template: str, num_thread: int) -> str:
    return template.replace("{{NUM_THREAD}}", str(num_thread))


def verify_download(path: Path, model: PinnedModel) -> None:
    if path.stat().st_size != model.bytes:
        raise SetupError(f"{model.file}: {path.stat().st_size} bytes, expected {model.bytes}")
    got = sha256_file(path)
    if got != model.sha256:
        raise SetupError(f"{model.file}: sha256 {got}, expected {model.sha256}")


def download(model: PinnedModel, dest: Path) -> None:
    part = dest.with_suffix(dest.suffix + ".part")
    url = HF_URL.format(repo=model.hf_repo, revision=model.revision, file=model.file)
    typer.echo(f"downloading {url}")
    with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as resp:
        resp.raise_for_status()
        with part.open("wb") as f:
            for chunk in resp.iter_bytes(1 << 20):
                f.write(chunk)
    try:
        verify_download(part, model)
    except SetupError:
        part.unlink(missing_ok=True)  # never leave an unverified file behind
        raise
    part.replace(dest)


def register(app: typer.Typer) -> None:
    llm_app = typer.Typer(help="Local LLM runtime (ADR-0041).", no_args_is_help=True)
    app.add_typer(llm_app, name="llm")

    @llm_app.command("setup")
    def setup(
        models_dir: Annotated[
            Path, typer.Option(envvar="EVIDENCERAG_MODELS_DIR", help="Mounted at /models:ro.")
        ] = DEFAULT_MODELS_DIR,
        lock: Annotated[Path, typer.Option(help="models.lock")] = REPO_ROOT
        / "deploy"
        / "llm"
        / "models.lock",
        only: Annotated[list[str] | None, typer.Option(help="Model name; repeatable.")] = None,
        ollama: Annotated[
            str, typer.Option(help="Command that runs ollama in the runtime.")
        ] = "docker compose exec -T llm ollama",
        num_thread: Annotated[int | None, typer.Option(help="Default: physical cores.")] = None,
    ) -> None:
        """Download, verify and `ollama create` every pinned model (all or --only)."""
        models = [m for m in load_lock(lock) if not only or m.name in only]
        if not models:
            typer.echo("no matching models in the lock", err=True)
            raise typer.Exit(2)
        models_dir.mkdir(parents=True, exist_ok=True)
        try:
            for m in models:
                require_pinned(m)
            threads = num_thread or physical_cores()
            for m in models:
                target = models_dir / m.file
                if matches(target, m):
                    typer.echo(f"{m.name}: {m.file} already verified")
                else:
                    download(m, target)
                template = lock.parent / f"Modelfile.{m.name}"
                mf = models_dir / f"Modelfile.{m.name}"
                mf.write_text(render_modelfile(template.read_text("utf-8"), threads), "utf-8")
                cmd = [*shlex.split(ollama), "create", m.name, "-f", f"/models/{mf.name}"]
                typer.echo(f"{m.name}: num_thread={threads}: {' '.join(cmd)}")
                subprocess.run(cmd, check=True, timeout=1800)
        except (SetupError, httpx.HTTPError, subprocess.SubprocessError) as exc:
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(1) from exc
