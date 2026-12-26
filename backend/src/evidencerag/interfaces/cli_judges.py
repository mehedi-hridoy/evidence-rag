"""CLI: ``evidencerag judge <run_id> --model ...`` (EVAL-7). Registered from ``cli.py``.

Off in CI by construction: it needs ``EVIDENCERAG_LLM_PROVIDER=openai`` (the local Ollama
profile) and is never called by a test or workflow.
"""

from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from evidencerag.adapters.golden import GoldenFormatError, load_golden
from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.llm_cache import PgLLMCacheStore
from evidencerag.interfaces.cli_runs import with_pool
from evidencerag.services import judges
from evidencerag.services.call_budget import DEFAULT_MAX_LLM_CALLS
from evidencerag.settings import Settings


def register(app: typer.Typer) -> None:
    @app.command("judge")
    def judge_cmd(
        run_id: Annotated[UUID, typer.Argument(help="A finished answer run.")],
        model: Annotated[str, typer.Option("--model", help="Judge model (not the generator's).")],
        golden: Annotated[Path, typer.Option("--golden", help="Golden file the run used.")],
        rubric: Annotated[
            str, typer.Option("--rubric", help="correctness, faithfulness or both.")
        ] = "both",
        max_llm_calls: Annotated[
            int, typer.Option("--max-llm-calls", min=1, help="Cap on uncached judge calls.")
        ] = DEFAULT_MAX_LLM_CALLS,
    ) -> None:
        """Judge the answers of a run (correctness 1/0.5/0, faithfulness 1/0) into metric_values.

        Refuses a judge from the generator's family. Replays the response cache; running twice
        makes no new call. Needs the local LLM profile (deploy/llm/local.env).
        """
        if rubric not in ("both", *judges.ALL_JUDGES):
            raise typer.BadParameter("--rubric must be correctness, faithfulness or both")
        settings = Settings()
        if settings.llm_provider != "openai":
            typer.echo(
                "error: judges need a real LLM: set EVIDENCERAG_LLM_PROVIDER=openai"
                " (deploy/llm/local.env)",
                err=True,
            )
            raise typer.Exit(1)
        try:
            golden_set = load_golden(golden)
        except (GoldenFormatError, OSError) as exc:
            typer.echo(f"error: golden file {golden}: {exc}", err=True)
            raise typer.Exit(1) from exc
        which = judges.ALL_JUDGES if rubric == "both" else (rubric,)

        async def go(pool: Pool) -> judges.JudgeOutcome:
            http = OpenAICompatClient(
                settings.llm_base_url,
                settings.llm_api_key.get_secret_value(),
                first_token_timeout_s=settings.llm_first_token_timeout_s,
                reasoning_effort=settings.llm_reasoning_effort,
            )
            llm = CachedLLMClient(
                http,
                PgLLMCacheStore(pool),
                namespace=f"openai:{settings.llm_runtime_id or settings.llm_base_url}",
                reasoning_effort=settings.llm_reasoning_effort,
            )
            try:
                return await judges.judge_run(
                    pool,
                    run_id=run_id,
                    golden=golden_set,
                    llm=llm,
                    judge_model=model,
                    which=which,
                    max_llm_calls=max_llm_calls,
                    provider=settings.llm_provider,
                )
            finally:
                await http.aclose()

        out = with_pool(go)
        typer.echo(
            f"judge {out.judge_model} on run {out.run_id}: written={out.written}"
            f" existing={out.existing} not_applicable={out.not_applicable}"
            f" no_answer={out.no_answer} parse_errors={out.parse_errors}"
            f" llm_errors={out.llm_errors} calls={out.calls} cache_hits={out.cache_hits}"
            + (f" STOPPED={out.stopped}" if out.stopped else "")
        )
        if out.stopped:
            raise typer.Exit(2)
