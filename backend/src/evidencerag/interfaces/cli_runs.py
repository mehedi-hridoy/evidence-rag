"""CLI commands for evaluation runs and metrics (WB-1, WB-2). Registered from ``cli.py``."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.factory import make_embedder_pair
from evidencerag.adapters.git import GitError, current_commit
from evidencerag.adapters.golden import GoldenFormatError, GoldenSet, load_golden
from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.factory import make_llm_clients
from evidencerag.adapters.pipeline_yaml import PipelineYamlError, load_pipeline_yaml
from evidencerag.adapters.rerankers.factory import make_reranker
from evidencerag.adapters.storage import pipeline_configs
from evidencerag.adapters.storage import traces as traces_repo
from evidencerag.adapters.storage.db import Pool, create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.adapters.verifiers.factory import make_multilingual_verifier, make_verifier
from evidencerag.core.embedding import Embedder
from evidencerag.core.evaluation.split import Split
from evidencerag.domain.ids import RunId
from evidencerag.domain.pipeline import ChatConfig
from evidencerag.domain.retrieval import Reranker
from evidencerag.domain.verification import Verifier
from evidencerag.services import metrics, runs, variance
from evidencerag.services.call_budget import DEFAULT_MAX_LLM_CALLS
from evidencerag.services.engine import EngineDeps
from evidencerag.services.errors import (
    InvalidPipelineConfig,
    RunNotFound,
    ServiceError,
)
from evidencerag.settings import Settings

EXIT_2_CODES = frozenset({"cost_cap_exceeded", "run_mismatch"})


def with_pool[T](fn: Callable[[Pool], Awaitable[T]]) -> T:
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
        # run_mismatch and cost_cap_exceeded are refusals the caller must tell apart (ADR-0040)
        raise typer.Exit(2 if exc.code in EXIT_2_CODES else 1) from exc


def _load_golden(path: Path) -> GoldenSet:
    try:
        return load_golden(path)
    except (GoldenFormatError, OSError) as exc:
        typer.echo(f"error: golden file {path}: {exc}", err=True)
        raise typer.Exit(1) from exc


def _is_config_file(value: str) -> bool:
    return "/" in value or "\\" in value or value.lower().endswith((".yaml", ".yml"))


def _answer_setup(
    pool: Pool,
    settings: Settings,
    body: dict[str, object],
    embedder: Embedder,
    namespace_suffix: str | None = None,
) -> tuple[EngineDeps, Verifier | None, Callable[[], Awaitable[None]]]:
    """The engine deps (replay-cached LLM, plus the ``verify.multilingual`` verifier), the
    verifier named by the config's ``verify`` block, and a closer for the HTTP client."""
    parsed = runs.parse_retrieval_config(dict(body))
    try:
        chat = ChatConfig.from_body(parsed.body, parsed.config_hash)
    except ValueError as exc:
        raise InvalidPipelineConfig(f"--answer: {exc}") from exc
    clients = make_llm_clients(settings, pool, cache_fake=True)
    cached = clients.cached
    if namespace_suffix is not None:
        if not isinstance(cached, CachedLLMClient):
            raise InvalidPipelineConfig("variance mode needs the cached LLM client")
        cached = cached.with_namespace_suffix(namespace_suffix)
    http = clients.http
    multilingual = None if chat.verify is None else chat.verify.multilingual
    deps = EngineDeps(
        pool=pool,
        query_embedder=embedder,
        llm=cached,
        llm_provider=settings.llm_provider,
        multilingual_verifier=None
        if multilingual is None
        else make_multilingual_verifier(multilingual, llm=cached, default_model=chat.model),
        num_ctx=settings.llm_num_ctx,
    )
    verifier = (
        None
        if chat.verify is None
        else make_verifier(chat.verify, llm=cached, default_model=chat.model)
    )

    async def close() -> None:
        if http is not None:
            await http.aclose()

    return deps, verifier, close


def _echo_variance(out: variance.VarianceOutcome) -> None:
    typer.echo(f"variance: repeats={len(out.run_ids)} questions={len(out.question_ids)}")
    for rid, status, fresh in zip(out.run_ids, out.statuses, out.fresh_calls, strict=True):
        typer.echo(f"run {rid} {status}: fresh_calls={fresh}")
    if out.incomplete_run_id is not None:
        typer.echo(f"incomplete repeat excluded from the summary: run {out.incomplete_run_id}")
    for metric, st in out.summary.items():
        sd = "n/a" if st.sd is None else f"{st.sd:.4f}"
        typer.echo(
            f"{metric}: mean={st.mean:.4f} sd={sd} min={st.min:.4f} max={st.max:.4f} n={st.n}"
        )


def register(app: typer.Typer) -> None:
    @app.command("run")
    def run_cmd(
        golden: Annotated[Path, typer.Option("--golden", help="golden/<corpus>/v<N>.jsonl")],
        config: Annotated[
            str | None,
            typer.Option("--config", help="Pipeline config YAML file, or a stored config name."),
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
        answer: Annotated[
            bool,
            typer.Option(
                "--answer",
                help="Answer mode: generate and verify answers (also needed to resume one).",
            ),
        ] = False,
        max_llm_calls: Annotated[
            int,
            typer.Option(
                "--max-llm-calls",
                min=0,
                help="Cap on uncached LLM calls in an answer run (cache hits are free).",
            ),
        ] = DEFAULT_MAX_LLM_CALLS,
        repeats: Annotated[
            int | None,
            typer.Option(
                "--repeats",
                min=1,
                help="Variance mode: N answer runs, each in cache namespace variance:<tag>:<i>.",
            ),
        ] = None,
        sample: Annotated[
            int | None, typer.Option("--sample", min=1, help="Variance mode: K questions.")
        ] = None,
        seed: Annotated[int, typer.Option("--seed", help="Variance mode: sample seed.")] = 0,
        tag: Annotated[
            str | None, typer.Option("--tag", help="Variance mode: names the cache namespaces.")
        ] = None,
    ) -> None:
        """Run a pipeline config over a golden split, or resume a run (resumable).

        --config is a YAML file (a path or *.yaml; stored on first use, same content = same
        hash) or the name of an already stored config. With --resume, --build and --split
        are optional; when given they must match the run or the resume is refused.

        With --answer the run generates and verifies answers (config needs `model`). Exit code 2:
        the cost cap would be exceeded, or the run does not match (mode, verifier, config).

        With --repeats the whole job is checked against --max-llm-calls up front and stops at
        the first repeat that does not complete. Re-running the same --tag is the resume path
        (new runs; finished calls replay from the cache). --resume does not apply to variance runs.
        """
        variance_mode = repeats is not None
        if variance_mode:
            if resume is not None or retry_failed or not answer:
                raise typer.BadParameter("--repeats needs --answer and is a new run (no --resume)")
            if sample is None or tag is None:
                raise typer.BadParameter("--repeats needs --sample and --tag")
        elif sample is not None or tag is not None:
            raise typer.BadParameter("--sample and --tag only apply with --repeats")
        if resume is None and (config is None or build is None):
            raise typer.BadParameter("--config and --build are required for a new run")
        if split == Split.TEST and not allow_test:
            raise typer.BadParameter("the test split needs --allow-test (milestone gates only)")
        golden_set = _load_golden(golden)
        file_config = None
        if config is not None and _is_config_file(config):
            try:
                file_config = load_pipeline_yaml(Path(config))
            except PipelineYamlError as exc:
                typer.echo(f"error: {exc}", err=True)
                raise typer.Exit(1) from exc
        try:
            from_env = Settings()
            embedder_base = make_embedder_pair(
                from_env.embedder, api_key=from_env.embedder_api_key.get_secret_value()
            )[0]
        except RuntimeError as exc:  # e.g. the e5 extra is not installed
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(1) from exc
        try:
            reranker: Reranker | None = make_reranker(Settings().reranker)  # lazy model load
        except RuntimeError:  # no `model` extra: only configs with rerank.enabled fail
            reranker = None
        try:
            commit = current_commit()
        except GitError as exc:
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(1) from exc

        async def go(pool: Pool) -> runs.RunOutcome | variance.VarianceOutcome:
            settings = Settings()
            async with pool.connection() as conn:
                if resume is not None:
                    run = await traces_repo.get_run(conn, resume)
                    if run is None:
                        raise RunNotFound(f"Run {resume} not found")
                    stored = await pipeline_configs.get_by_hash(conn, run.config_hash)
                    if stored is None:
                        raise InvalidPipelineConfig(f"config {run.config_hash} is not stored")
                    if file_config is not None and file_config.config_hash != run.config_hash:
                        raise InvalidPipelineConfig(
                            f"--config hashes to {file_config.config_hash}, but run {resume}"
                            f" used config {run.config_hash}"
                        )
                    name, body = stored.name, stored.body
                elif file_config is not None:
                    name, body = file_config.name, file_config.body
                else:
                    assert config is not None
                    found = await pipeline_configs.list_by_name(conn, config)
                    if not found:
                        raise InvalidPipelineConfig(f"no pipeline config named {config!r}")
                    if len({c.config_hash for c in found}) > 1:
                        hashes = ", ".join(sorted({c.config_hash for c in found}))
                        raise InvalidPipelineConfig(
                            f"config name {config!r} has several versions ({hashes});"
                            " pass the YAML file instead"
                        )
                    name, body = config, found[0].body
            if repeats is not None:
                assert build is not None and sample is not None and tag is not None
                closers: list[Callable[[], Awaitable[None]]] = []

                def setup(suffix: str) -> tuple[EngineDeps, Verifier | None]:
                    d, v, c = _answer_setup(
                        pool,
                        settings,
                        body,
                        CachedEmbedder(embedder_base, PgEmbeddingCache(pool)),
                        suffix,
                    )
                    closers.append(c)
                    return d, v

                try:
                    return await variance.run_variance(
                        pool,
                        repeats=repeats,
                        sample=sample,
                        seed=seed,
                        tag=tag,
                        build_id=build,
                        config_body=body,
                        config_name=name,
                        golden=golden_set,
                        split=split or Split.DEV,
                        git_commit=commit,
                        embedder=CachedEmbedder(embedder_base, PgEmbeddingCache(pool)),
                        setup=setup,
                        reranker=reranker,
                        max_llm_calls=max_llm_calls,
                        verify_timeout_s=settings.eval_verify_timeout_s,
                    )
                finally:
                    for c in closers:
                        await c()
            deps: EngineDeps | None = None
            verifier: Verifier | None = None
            close: Callable[[], Awaitable[None]] | None = None
            if answer:
                deps, verifier, close = _answer_setup(
                    pool, settings, body, CachedEmbedder(embedder_base, PgEmbeddingCache(pool))
                )
            mode: runs.Mode = "answer" if answer else "retrieval"
            try:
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
                        mode=mode,
                        verifier=verifier,
                        multilingual_verifier=None if deps is None else deps.multilingual_verifier,
                        llm=None if deps is None else deps.llm,
                        max_llm_calls=max_llm_calls,
                    )
                else:
                    run_id = RunId(resume)
                return await runs.execute_run(
                    pool,
                    run_id=run_id,
                    config_body=body,
                    golden=golden_set,
                    embedder=CachedEmbedder(embedder_base, PgEmbeddingCache(pool)),
                    git_commit=commit,
                    retry_failed=retry_failed,
                    build_id=build,
                    split=split,
                    reranker=reranker,
                    mode=mode,
                    engine=deps,
                    verifier=verifier,
                    max_llm_calls=max_llm_calls,
                    verify_timeout_s=settings.eval_verify_timeout_s,
                )
            finally:
                if close is not None:
                    await close()

        out = with_pool(go)
        if isinstance(out, variance.VarianceOutcome):
            _echo_variance(out)
            return
        typer.echo(
            f"run {out.run_id} {out.status}: done={out.done} failed={out.failed}"
            f" unfinished={out.unfinished}"
        )

    config_app = typer.Typer(help="Pipeline config files.", no_args_is_help=True)
    app.add_typer(config_app, name="config")

    @config_app.command("show")
    def config_show(
        path: Annotated[Path, typer.Argument(help="Pipeline config YAML file.")],
    ) -> None:
        """Validate a config file and print its name, normalized body and hash."""
        try:
            cfg = load_pipeline_yaml(path)
        except PipelineYamlError as exc:
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(1) from exc
        typer.echo(f"name: {cfg.name}")
        typer.echo(f"hash: {cfg.config_hash}")
        typer.echo(json.dumps(cfg.body, indent=2, sort_keys=True))

    @app.command("metrics")
    def metrics_cmd(
        run_id: Annotated[UUID, typer.Argument(help="Run id.")],
        golden: Annotated[Path, typer.Option("--golden", help="Golden file the run used.")],
    ) -> None:
        """Compute (or complete) the retrieval metrics of a run from its stored traces."""
        golden_set = _load_golden(golden)
        out = with_pool(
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
        sets = [_load_golden(p) for p in golden]
        outcomes, unmatched = with_pool(
            lambda pool: metrics.backfill_metrics(pool, golden_sets=sets)
        )
        for o in outcomes:
            typer.echo(f"run {o.run_id}: traces={o.traces} new={o.written} existing={o.existing}")
        for rid in unmatched:
            typer.echo(f"run {rid}: skipped (no matching golden file)", err=True)
