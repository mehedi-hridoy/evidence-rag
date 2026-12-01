from pathlib import Path

import typer

from evidencerag.adapters.corpus.fastapi_docs import (
    build_manifest,
    fetch_corpus,
    format_manifest,
    parse_manifest,
    verify_manifest,
)
from evidencerag.adapters.storage.migrate import run_migrations
from evidencerag.settings import Settings

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """EvidenceRAG command-line interface."""


@app.command()
def migrate() -> None:
    """Apply pending SQL migrations."""
    for result in run_migrations(Settings().database_url):
        typer.echo(f"{result.status:>8}  {result.version:04d}_{result.name}")


def _repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "docs").is_dir() and (parent / "backend").is_dir():
            return parent
    raise typer.BadParameter("run from the repository checkout (docs/ and backend/ not found)")


@app.command("fetch-corpus-a")
def fetch_corpus_a(
    verify: bool = typer.Option(False, "--verify", help="Only check files against the manifest."),
    write_manifest: bool = typer.Option(False, "--write-manifest", help="Rewrite the manifest."),
) -> None:
    """Fetch the pinned FastAPI English docs into corpus/fastapi/ (or verify them)."""
    if verify and write_manifest:
        raise typer.BadParameter("--verify and --write-manifest cannot be combined")
    root = _repo_root()
    dest = root / "corpus" / "fastapi"
    manifest_path = root / "docs" / "corpus" / "fastapi-manifest.tsv"
    if not verify:
        fetch_corpus(dest)
        if write_manifest:
            manifest_path.write_text(format_manifest(build_manifest(dest)))
    expected = parse_manifest(manifest_path.read_text())
    problems = verify_manifest(dest, expected)
    for p in problems:
        typer.echo(p, err=True)
    if problems:
        raise typer.Exit(1)
    typer.echo(f"ok: {len(expected)} files match manifest")
