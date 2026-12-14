"""Resumable retrieval-only run executor (WB-1, ADR-0028 §5-6).

A run is one pipeline config over one golden split: exactly one trace per question.
``start_run`` freezes the question list (all ``run_items`` pending) in one transaction.
``execute_run`` takes a session advisory lock (one runner per run), then for each pending
item, in ``question_id`` order, writes the trace and marks the item ``done`` in ONE
transaction. A per-question error marks the item ``failed`` and the run goes on. A crash
loses at most the item in flight; ``resume`` repeats this for the items still pending.
"""

import logging
import platform
from dataclasses import dataclass
from importlib import metadata
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.golden import GoldenSet
from evidencerag.adapters.storage import build_content, pipeline_configs
from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage import index_builds as builds_repo
from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.embedding import Embedder
from evidencerag.core.evaluation.retrieval_metrics import select_within_budget
from evidencerag.core.evaluation.split import Split
from evidencerag.core.lexical.tokenize import TOKENIZER_VERSION
from evidencerag.domain.ids import IndexBuildId, QuestionId, RunId
from evidencerag.domain.index_build import BuildStatus, IndexBuild
from evidencerag.domain.pipeline import RetrievalConfig, normalized_config_hash
from evidencerag.domain.question import Question
from evidencerag.domain.retrieval import Reranker
from evidencerag.domain.trace import ContextStage, RerankStage, Trace
from evidencerag.services.errors import (
    BuildNotFound,
    BuildNotReady,
    InvalidPipelineConfig,
    RunBusy,
    RunMismatch,
    RunNotFound,
)
from evidencerag.services.lexical_index import LexicalIndexCache
from evidencerag.services.rerank import rerank_chunks
from evidencerag.services.retrieval import retrieve

logger = logging.getLogger(__name__)
Conn = AsyncConnection[TupleRow]

MAX_ERROR_CHARS = 500


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedConfig:
    retrieval: RetrievalConfig
    body: dict[str, Any]  # normalized
    config_hash: str


def parse_retrieval_config(body: dict[str, Any]) -> ParsedConfig:
    """Validate with the shared strict parser; returns the config, normalized body and its hash."""
    try:
        normalized, config_hash = normalized_config_hash(body)
    except ValueError as exc:
        raise InvalidPipelineConfig(f"config: {exc}") from exc
    return ParsedConfig(
        retrieval=RetrievalConfig.from_normalized(normalized),
        body=normalized,
        config_hash=config_hash,
    )


def _environment(golden: GoldenSet) -> dict[str, Any]:
    return {
        "golden_sha256": golden.sha256,
        "python": platform.python_version(),
        "tokenizer_version": TOKENIZER_VERSION,
        "numpy": metadata.version("numpy"),
        "psycopg": metadata.version("psycopg"),
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class RunOutcome:
    run_id: RunId
    status: str  # completed | incomplete
    done: int  # items finished in this call
    failed: int  # items failed in this call
    unfinished: int  # items still pending or failed afterwards


async def _ready_build(conn: Conn, build_id: UUID) -> IndexBuild:
    build = await builds_repo.get(conn, build_id)
    if build is None:
        raise BuildNotFound(f"Build {build_id} not found")
    if build.status != BuildStatus.READY:
        raise BuildNotReady(f"Build {build_id} is not ready")
    return build


async def start_run(
    pool: Pool,
    *,
    build_id: UUID,
    config_body: dict[str, Any],
    golden: GoldenSet,
    split: Split,
    git_commit: str,
    config_name: str = "run",
    environment: dict[str, Any] | None = None,
) -> RunId:
    """Create the run and its pending items. Does not execute anything.

    The config body is stored in ``pipeline_configs`` (idempotent), so ``runs.config_hash``
    always names a stored config (ADR-0028 §1).
    """
    parsed = parse_retrieval_config(config_body)
    config_body, config_hash = parsed.body, parsed.config_hash
    questions = golden.split(split)
    if not questions:
        raise InvalidPipelineConfig(f"golden split {split.value!r} has no questions")
    async with pool.connection() as conn:
        build = await _ready_build(conn, build_id)
        async with conn.transaction():
            await pipeline_configs.insert_or_get(conn, name=config_name, body=config_body)
        return await repo.create_run(
            conn,
            build_id=build.id,
            config_hash=config_hash,
            dataset=golden.dataset,
            dataset_version=golden.version,
            split=split.value,
            git_commit=git_commit,
            environment={**_environment(golden), **(environment or {})},
            questions=questions,
        )


async def execute_run(
    pool: Pool,
    *,
    run_id: UUID,
    config_body: dict[str, Any],
    golden: GoldenSet,
    embedder: Embedder,
    git_commit: str,
    retry_failed: bool = False,
    build_id: UUID | None = None,
    split: Split | None = None,
    lexical: LexicalIndexCache | None = None,
    reranker: Reranker | None = None,
) -> RunOutcome:
    """Process the pending (and with ``retry_failed`` the failed) items of a run.

    Used for the first execution and for every resume. Refuses (``RunMismatch``) when the run's
    config hash, dataset, version, golden file hash or git commit differ from the ones given
    here, when ``build_id`` or ``split`` are given and differ, or when the embedder is not the
    one the build was made with.
    """
    parsed = parse_retrieval_config(config_body)
    config, config_hash = parsed.retrieval, parsed.config_hash
    if config.rerank is not None and config.rerank.enabled and reranker is None:
        raise ValueError("config enables rerank but no reranker was given")
    # One dedicated connection: the advisory lock is per session, so it dies with it.
    async with pool.connection() as conn:
        await conn.set_autocommit(True)
        try:
            return await _execute(
                conn,
                run_id,
                config,
                config_hash,
                golden,
                embedder,
                git_commit,
                retry_failed,
                build_id,
                split,
                lexical or LexicalIndexCache(),
                reranker,
            )
        finally:
            try:
                await repo.unlock_all(conn)
                await conn.set_autocommit(False)
            except BaseException:
                await conn.close()  # a session lock must never go back to the pool


async def _execute(
    conn: Conn,
    run_id: UUID,
    config: RetrievalConfig,
    config_hash: str,
    golden: GoldenSet,
    embedder: Embedder,
    git_commit: str,
    retry_failed: bool,
    build_id: UUID | None,
    split: Split | None,
    lexical: LexicalIndexCache,
    reranker: Reranker | None,
) -> RunOutcome:
    run = await repo.get_run(conn, run_id)
    if run is None:
        raise RunNotFound(f"Run {run_id} not found")
    mismatches = [
        name
        for name, ours, theirs in (
            ("config_hash", config_hash, run.config_hash),
            ("git_commit", git_commit, run.git_commit),
            ("dataset", golden.dataset, run.dataset),
            ("dataset_version", golden.version, run.dataset_version),
        )
        if ours != theirs
    ]
    if build_id is not None and build_id != run.build_id:
        mismatches.append("build_id")
    if split is not None and split.value != run.split:
        mismatches.append("split")
    stored_tokenizer = run.environment.get("tokenizer_version")
    if stored_tokenizer is not None and stored_tokenizer != TOKENIZER_VERSION:
        mismatches.append("tokenizer_version")
    stored_sha = run.environment.get("golden_sha256")
    if golden.sha256 and stored_sha and golden.sha256 != stored_sha:
        mismatches.append("golden file contents")
    if mismatches:
        raise RunMismatch(f"Run {run_id} was made with a different {', '.join(mismatches)}")
    if not await repo.try_lock_run(conn, run_id):
        raise RunBusy(f"Run {run_id} is being executed by another runner")
    build = await _ready_build(conn, run.build_id)
    if (embedder.model_id, embedder.revision) != (build.embed_model, build.embed_revision):
        raise RunMismatch(
            f"Embedder {embedder.model_id}@{embedder.revision} differs from the build's "
            f"{build.embed_model}@{build.embed_revision}"
        )
    by_id = {q.id: q for q in golden.questions}

    todo = await repo.pending_question_ids(conn, run.id, include_failed=retry_failed)
    unknown = [q for q in todo if QuestionId(q) not in by_id]
    if unknown:
        raise RunMismatch(f"Golden set has no question(s) {unknown[:5]} of run {run_id}")
    if not todo and run.status == "completed":
        return RunOutcome(run_id=run.id, status="completed", done=0, failed=0, unfinished=0)
    await repo.set_run_running(conn, run.id)

    done = failed = 0
    for question_id in todo:
        try:
            trace = await _answer(
                conn,
                build,
                config,
                run.config_hash,
                by_id[QuestionId(question_id)],
                embedder,
                lexical,
                reranker,
            )
            await repo.complete_item(conn, run.id, question_id, trace)
            done += 1
        except Exception as exc:  # per-question isolation; BaseException (crash) propagates
            message = (
                f"{type(exc).__name__}: {exc}"[:MAX_ERROR_CHARS]
                .replace("\x00", "")
                .encode("utf-8", "replace")
                .decode("utf-8")
            )
            logger.warning("run %s question %s failed: %s", run.id, question_id, message)
            await repo.fail_item(conn, run.id, question_id, message)
            failed += 1

    unfinished = await repo.count_unfinished(conn, run.id)
    status = "completed" if unfinished == 0 else "incomplete"
    await repo.finish_run(conn, run.id, status)
    return RunOutcome(run_id=run.id, status=status, done=done, failed=failed, unfinished=unfinished)


async def _answer(
    conn: Conn,
    build: IndexBuild,
    config: RetrievalConfig,
    config_hash: str,
    question: Question,
    embedder: Embedder,
    lexical: LexicalIndexCache,
    reranker: Reranker | None,
) -> Trace:
    retrieved = await retrieve(
        conn, build=build, query=question.text, config=config, embedder=embedder, lexical=lexical
    )
    spans = await build_content.chunk_spans(conn, [h.chunk_id for h in retrieved.hits])
    ranked = [spans[h.chunk_id] for h in retrieved.hits]
    rerank_stage: RerankStage | None = None
    rr = config.rerank
    if rr is not None and rr.enabled:
        assert reranker is not None  # checked in execute_run
        # Same text source as the chat engine (chunks_repo.load_context), so runs measure it.
        texts = await chunks_repo.load_context(conn, retrieved.hits)
        reranked, rerank_stage = await rerank_chunks(reranker, question.text, texts, rr)
        ranked = [spans[c.chunk_id] for c in reranked]
    selected = select_within_budget(ranked, config.budget_tokens)
    return Trace(
        origin="eval",
        build_id=IndexBuildId(build.id),
        config_hash=config_hash,
        query=question.text,
        vector=retrieved.vector,
        bm25=retrieved.bm25,
        fused=retrieved.fused,
        rerank=rerank_stage,
        context=ContextStage(
            chunks=tuple(c.id for c in selected),
            history_turns=0,
            dropped_turns=0,
            tokens=sum(c.token_count for c in selected),
        ),
    )
