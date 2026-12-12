"""CLI commands for evaluation runs and metrics (WB-1, WB-2). Registered from ``cli.py``."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.e5 import E5Embedder
from evidencerag.adapters.git import GitError, current_commit
from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.storage import pipeline_configs
from evidencerag.adapters.storage import traces as traces_repo
from evidencerag.adapters.storage.db import Pool, create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.core.evaluation.split import Split
from evidencerag.domain.ids import RunId
from evidencerag.services import metrics, runs
from evidencerag.services.errors import InvalidPipelineConfig, RunNotFound, ServiceError
from evidencerag.settings import Settings


def _with_pool[T](fn: Callable[[Pool], Awaitable[T]]) -> T:
    async def main() -> T:
        pool = create_pool(Settings().database_url)
        await pool.open()
        try:
            return await fn(pool)
        finally:
            await pool.close()

    try:
        return asyncio.run(main())
    except ServiceError as exc:
        typer.echo(f"error: {exc.message}", err=True)
        raise typer.Exit(1) from exc


def register(app: typer.Typer) -> None:
    @app.command("run")
    def run_cmd(
        golden: Annotated[Path, typer.Option("--golden", help="golden/<corpus>/v<N>.jsonl")],
        config: Annotated[
            str | None, typer.Option("--config", help="Pipeline config name (new runs).")
        ] = None,
        build: Annotated[
            UUID | None, typer.Option("--build", help="Ready index build (new runs).")
        ] = None,
        split: Annotated[
            Split | None, typer.Option("--split", help="Golden split (default dev).")
        ] = None,
        allow_test: Annotated[
            bool, typer.Option("--allow-test", help="Required for the test split.")
        ] = False,
        resume: Annotated[UUID | None, typer.Option("--resume", help="Resume this run.")] = None,
        retry_failed: Annotated[
            bool, typer.Option("--retry-failed", help="Also redo failed items.")
        ] = False,
    ) -> None:
        """Run a pipeline config over a golden split, or resume a run (resumable).

        Pipeline configs cannot be created from the CLI yet (YAML configs: #50); a config
        named here must already exist in pipeline_configs. With --resume, --build and --split
        are optional; when given they must match the run or the resume is refused.
        """
        if resume is None and (config is None or build is None):
            raise typer.BadParameter("--config and --build are required for a new run")
        if split == Split.TEST and not allow_test:
            raise typer.BadParameter("the test split needs --allow-test (milestone gates only)")
        golden_set = load_golden(golden)
        try:
            commit = current_commit()
        except GitError as exc:
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(1) from exc

        async def go(pool: Pool) -> runs.RunOutcome:
            async with pool.connection() as conn:
                if resume is not None:
                    run = await traces_repo.get_run(conn, resume)
                    if run is None:
                        raise RunNotFound(f"Run {resume} not found")
                    stored = await pipeline_configs.get_by_hash(conn, run.config_hash)
                    if stored is None:
                        raise InvalidPipelineConfig(f"config {run.config_hash} is not stored")
                    name, body = stored.name, stored.body
                else:
                    assert config is not None
                    found = await pipeline_configs.list_by_name(conn, config)
                    if not found:
                        raise InvalidPipelineConfig(f"no pipeline config named {config!r}")
                    name, body = config, found[-1].body
            if resume is None:
                assert build is not None
                run_id = await runs.start_run(
                    pool,
                    build_id=build,
                    config_body=body,
                    golden=golden_set,
                    split=split or Split.DEV,
                    git_commit=commit,
                    config_name=name,
                )
            else:
                run_id = RunId(resume)
            return await runs.execute_run(
                pool,
                run_id=run_id,
                config_body=body,
                golden=golden_set,
                embedder=CachedEmbedder(E5Embedder(), PgEmbeddingCache(pool)),
                git_commit=commit,
                retry_failed=retry_failed,
                build_id=build,
                split=split,
            )

        out = _with_pool(go)
        typer.echo(
            f"run {out.run_id} {out.status}: done={out.done} failed={out.failed}"
            f" unfinished={out.unfinished}"
        )

    @app.command("metrics")
    def metrics_cmd(
        run_id: Annotated[UUID, typer.Argument(help="Run id.")],
        golden: Annotated[Path, typer.Option("--golden", help="Golden file the run used.")],
    ) -> None:
        """Compute (or complete) the retrieval metrics of a run from its stored traces."""
        golden_set = load_golden(golden)
        out = _with_pool(
            lambda pool: metrics.compute_run_metrics(pool, run_id=run_id, golden=golden_set)
        )
        typer.echo(
            f"run {out.run_id}: traces={out.traces} new={out.written} existing={out.existing}"
        )

    @app.command("metrics-backfill")
    def metrics_backfill_cmd(
        golden: Annotated[list[Path], typer.Option("--golden", help="Golden file(s).")],
    ) -> None:
        """Recompute missing metric values for every run (after a metric or golden bump)."""
        sets = [load_golden(p) for p in golden]
        outcomes, unmatched = _with_pool(
            lambda pool: metrics.backfill_metrics(pool, golden_sets=sets)
        )
        for o in outcomes:
            typer.echo(f"run {o.run_id}: traces={o.traces} new={o.written} existing={o.existing}")
        for rid in unmatched:
            typer.echo(f"run {rid}: skipped (no matching golden file)", err=True)
