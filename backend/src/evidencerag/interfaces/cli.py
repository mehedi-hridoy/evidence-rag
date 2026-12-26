import asyncio
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from evidencerag.adapters.corpus.fastapi_docs import (
    build_manifest,
    fetch_corpus,
    format_manifest,
    parse_manifest,
    verify_manifest,
)
from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.factory import make_embedder_pair
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage.backfills import (
    backfill_document_languages,
    recompute_document_languages,
)
from evidencerag.adapters.storage.db import Pool, create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.adapters.storage.migrate import run_migrations
from evidencerag.core.chunking.fixed import FixedChunkerConfig
from evidencerag.domain.collection import Collection
from evidencerag.interfaces import parsers as parser_registry
from evidencerag.interfaces.cli_judges import register as register_judge_commands
from evidencerag.interfaces.cli_llm import register as register_llm_commands
from evidencerag.interfaces.cli_runs import register as register_run_commands
from evidencerag.services import collections as collections_service
from evidencerag.services.chunkers import fixed_chunker_spec
from evidencerag.services.errors import CollectionNotFound, ServiceError
from evidencerag.services.index_build import BuildOutcome, build_index
from evidencerag.services.ingest import IncomingFile, ingest_documents
from evidencerag.settings import Settings

app = typer.Typer(no_args_is_help=True)
register_run_commands(app)
register_llm_commands(app)
register_judge_commands(app)


@app.callback()
def main() -> None:
    """EvidenceRAG command-line interface."""


@app.command()
def migrate() -> None:
    """Apply pending SQL migrations."""
    url = Settings().database_url
    for result in run_migrations(url):
        typer.echo(f"{result.status:>8}  {result.version:04d}_{result.name}")
    typer.echo(f"backfill  documents.language: {backfill_document_languages(url)}")


@app.command("backfill-language")
def backfill_language(
    recompute: Annotated[
        bool, typer.Option("--recompute", help="Recompute ALL documents, not only NULL ones.")
    ] = False,
) -> None:
    """Recompute stored document languages after the ``text_language`` rule changes (#161).

    Without ``--recompute`` this only fills NULL document languages (what ``migrate`` does).
    ``--recompute`` relabels every document. Idempotent: a second run changes 0 rows.
    Run items are deliberately left alone: their language strata are frozen when the run
    starts, and rewriting them would change past reports while ``git_commit`` and
    ``config_hash`` stay the same (EVAL-13).
    """
    url = Settings().database_url
    if not recompute:
        typer.echo(f"documents.language: filled {backfill_document_languages(url)}")
        return
    scanned, changed = recompute_document_languages(url)
    typer.echo(f"documents.language: scanned {scanned}, changed {changed}")


INGEST_BATCH = 50


async def _find_or_create_collection(
    pool: Pool, name: str, *, create: bool, test_data: bool = False
) -> Collection | None:
    async with pool.connection() as conn:
        found = await collections_repo.get_by_name(conn, name)
    if found is not None or not create:
        return found
    return await collections_service.create_collection(
        pool, name, visitor=None, test_data=test_data
    )


async def _ingest(
    folder: Path, name: str, settings: Settings, *, test_set: bool = False
) -> tuple[Collection, int, int]:
    parsers = parser_registry.PARSERS
    suffixes = set(parsers.keys())
    files = sorted(
        p
        for p in folder.rglob("*")
        if p.is_file()
        and p.suffix.lower() in suffixes
        and not any(part.startswith(".") for part in p.relative_to(folder).parts)
    )
    incoming: list[IncomingFile] = []
    for p in files:
        rel = p.relative_to(folder).as_posix()
        if p.stat().st_size > settings.max_file_bytes:
            raise typer.BadParameter(f"{rel!r} exceeds the per-file size limit")
        incoming.append(IncomingFile(filename=rel, data=p.read_bytes()))
    pool = create_pool(settings.database_url)
    await pool.open(wait=True)
    try:
        collection = await _find_or_create_collection(pool, name, create=True, test_data=test_set)
        assert collection is not None
        created = duplicate = 0
        for i in range(0, len(incoming), INGEST_BATCH):
            outcomes = await ingest_documents(
                pool, parsers, collection.id, incoming[i : i + INGEST_BATCH]
            )
            created += sum(o.status == "created" for o in outcomes)
            duplicate += sum(o.status == "duplicate" for o in outcomes)
        return collection, created, duplicate
    finally:
        await pool.close()


@app.command()
def ingest(
    folder: Annotated[
        Path,
        typer.Argument(exists=True, file_okay=False, help="Folder of .md, .txt and .pdf files."),
    ],
    collection: Annotated[
        str, typer.Option("--collection", help="Collection name (created if new).")
    ],
    test_set: Annotated[
        bool, typer.Option("--test-set", help="A new collection is test data, hidden in the app.")
    ] = False,
) -> None:
    """Upload every .md, .txt and .pdf file under FOLDER into a collection."""
    try:
        coll, created, duplicate = asyncio.run(
            _ingest(folder, collection, Settings(), test_set=test_set)
        )
    except ServiceError as exc:
        typer.echo(f"error: {exc.message}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"collection {coll.name!r} ({coll.id}): {created} created, {duplicate} duplicate")


async def _build(name: str, settings: Settings, *, activate: bool) -> BuildOutcome:
    pool = create_pool(settings.database_url)
    await pool.open(wait=True)
    try:
        coll = await _find_or_create_collection(pool, name, create=False)
        if coll is None:
            raise CollectionNotFound(f"Collection {name!r} not found")
        embedder, tokenizer = make_embedder_pair(
            settings.embedder, api_key=settings.embedder_api_key.get_secret_value()
        )
        return await build_index(
            pool,
            collection_id=coll.id,
            chunker=fixed_chunker_spec(
                FixedChunkerConfig(
                    chunk_tokens=settings.chunk_tokens, overlap_tokens=settings.chunk_overlap_tokens
                )
            ),
            tokenizer=tokenizer,
            embedder=CachedEmbedder(embedder, PgEmbeddingCache(pool)),
            activate=activate,
        )
    finally:
        await pool.close()


@app.command()
def build(
    collection: Annotated[str, typer.Option("--collection", help="Collection name.")],
    activate: Annotated[
        bool, typer.Option("--activate/--no-activate", help="Make the build the active one.")
    ] = False,
) -> None:
    """Build an index for a collection (chunk sizes from settings); active only with --activate."""
    try:
        outcome = asyncio.run(_build(collection, Settings(), activate=activate))
    except (ServiceError, ValueError, RuntimeError) as exc:
        typer.echo(f"error: {getattr(exc, 'message', exc)}", err=True)
        raise typer.Exit(1) from exc
    b = outcome.build
    state = "created" if outcome.created else "reused existing build"
    typer.echo(
        f"build {b.id} {b.status.value} ({state}): {outcome.chunks} chunks, "
        f"{outcome.embedded} embedded, {outcome.cache_hits} cache hits"
    )


samples = typer.Typer(no_args_is_help=True, help="Sample collections of the public demo.")
app.add_typer(samples, name="samples")

CollectionRef = Annotated[str, typer.Argument(help="Collection id or name.")]


async def _set_sample(ref: str, settings: Settings, *, sample: bool) -> UUID:
    pool = create_pool(settings.database_url)
    await pool.open(wait=True)
    try:
        return await collections_service.set_sample(pool, ref, sample=sample)
    finally:
        await pool.close()


def _run_set_sample(ref: str, *, sample: bool) -> None:
    try:
        collection_id = asyncio.run(_set_sample(ref, Settings(), sample=sample))
    except ServiceError as exc:
        typer.echo(f"error: {exc.message}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{'marked' if sample else 'unmarked'} sample: {collection_id}")


@samples.command("mark")
def samples_mark(collection: CollectionRef) -> None:
    """Show a collection to every visitor of the demo, read only."""
    _run_set_sample(collection, sample=True)


@samples.command("unmark")
def samples_unmark(collection: CollectionRef) -> None:
    """Make a sample the operator's own again (hidden from visitors)."""
    _run_set_sample(collection, sample=False)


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
