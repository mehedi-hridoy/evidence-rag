import asyncio
import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

import httpx
import psycopg
from fastapi import Depends, FastAPI
from psycopg_pool import PoolTimeout

from evidencerag.adapters.auth.google import GoogleSignIn
from evidencerag.adapters.embedders.factory import make_embedder_pair
from evidencerag.adapters.llm.factory import make_llm_clients
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.adapters.rerankers.factory import make_reranker
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.verifiers.factory import (
    make_chat_multilingual_verifier,
    make_chat_verifier,
)
from evidencerag.core.chunking.fixed import FixedChunkerConfig
from evidencerag.core.embedding import Embedder
from evidencerag.core.llm import LLMClient
from evidencerag.core.rate_limit import Rate
from evidencerag.core.verification import Thresholds
from evidencerag.domain.document import Parser
from evidencerag.domain.retrieval import Reranker
from evidencerag.interfaces import parsers as parser_registry
from evidencerag.interfaces.api.access import (
    MIN_KEY_LEN,
    AccessControlMiddleware,
    parse_keys,
    parse_networks,
)
from evidencerag.interfaces.api.demo import VISITOR_HEADER, authorize
from evidencerag.interfaces.api.errors import register_error_handlers
from evidencerag.interfaces.api.middleware import (
    ApiHardeningHeadersMiddleware,
    BodySizeLimitMiddleware,
    EnvelopeCORSMiddleware,
    RequestIdMiddleware,
)
from evidencerag.interfaces.api.routers import (
    collections,
    comparisons,
    conversations,
    documents,
    evaluation,
    generations,
    health,
    index_builds,
    login,
    my_data,
    pipeline_configs,
    runs,
    traces,
)
from evidencerag.observability import configure_logging
from evidencerag.services.chunkers import chunker_spec
from evidencerag.services.config import ChatSetup
from evidencerag.services.engine import EngineDeps
from evidencerag.services.generations import GenerationRegistry
from evidencerag.services.index_build_jobs import IndexBuildJobs
from evidencerag.services.ingest import PassageCap
from evidencerag.services.lexical_index import LexicalIndexCache
from evidencerag.services.pacing import PassagePacer
from evidencerag.services.parse_queue import ParseQueue
from evidencerag.services.quota import Quota
from evidencerag.services.sweep import sweep_hourly
from evidencerag.services.warmup import warm_up
from evidencerag.settings import Settings

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    parsers: Mapping[str, Parser] | None = None,
    *,
    llm: LLMClient | None = None,
    query_embedder: Embedder | None = None,
    google_transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    """Run with ONE uvicorn worker: live generations are in memory (ADR-0031 §9).

    ``llm`` and ``query_embedder`` are test overrides; ``query_embedder`` replaces the one
    embedder instance shared by index builds and chat queries. ``google_transport`` lets tests
    answer for Google.
    """
    settings = settings or Settings()
    if settings.llm_provider == "openai" and not settings.llm_api_key.get_secret_value():
        raise RuntimeError("EVIDENCERAG_LLM_PROVIDER=openai requires EVIDENCERAG_LLM_API_KEY")
    access_keys = parse_keys(settings.access_keys.get_secret_value())
    if any(len(k) < MIN_KEY_LEN for k in access_keys):
        raise RuntimeError(f"EVIDENCERAG_ACCESS_KEYS entries must be at least {MIN_KEY_LEN} chars")
    if settings.demo:
        unsafe = [
            text
            for bad, text in (
                (settings.expose_docs, "EVIDENCERAG_EXPOSE_DOCS=false"),
                (not settings.rate_limit_enabled, "EVIDENCERAG_RATE_LIMIT_ENABLED=true"),
                (not settings.trusted_proxies, "EVIDENCERAG_TRUSTED_PROXIES"),
            )
            if bad
        ]
        if unsafe:
            raise RuntimeError(f"EVIDENCERAG_DEMO=true also requires: {', '.join(unsafe)}")
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        embedder, tokenizer = make_embedder_pair(
            settings.embedder, api_key=settings.embedder_api_key.get_secret_value()
        )  # may raise: before the pool
        embedder = query_embedder or embedder  # ONE instance: no second model load
        reranker: Reranker | None = None
        try:
            reranker = make_reranker(settings.reranker)  # model loads lazily on first use
        except RuntimeError:  # no `model` extra: only configs with rerank.enabled fail (clearly)
            logger.warning("reranker unavailable; rerank.enabled configs will fail")
        pool = create_pool(settings.database_url, settings.db_pool_max)
        await pool.open(wait=False)
        app.state.pool = pool
        http_llms: list[OpenAICompatClient] = []
        try:
            clients = make_llm_clients(settings, pool)
            http_llms = [c for c in (clients.http, *clients.chat_http) if c is not None]
            chat_llm = clients.raw
            # Replay cache is for evaluation runs only (PRD §6/§7); chat never uses it.
            app.state.cached_llm = clients.cached
            chat_llm = llm or chat_llm  # tests inject a configurable fake
            app.state.llm = chat_llm
            index_builds = IndexBuildJobs(
                pool,
                embedder,
                tokenizer,
                max_concurrent=settings.max_concurrent_builds,
                shutdown_grace_s=settings.build_shutdown_grace_s,
                pacer=PassagePacer(settings.demo_embed_passages_per_min) if settings.demo else None,
                batch=settings.demo_embed_batch,
            )
            app.state.index_builds = index_builds
            registry = GenerationRegistry(cancel_wait_s=settings.generation_cancel_wait_s)
            app.state.registry = registry
            app.state.engine_deps = EngineDeps(
                pool=pool,
                query_embedder=embedder,
                llm=chat_llm,
                llm_provider=settings.llm_provider,
                num_ctx=settings.llm_num_ctx,
                general_below=settings.general_below,
                rewrite_timeout_s=settings.rewrite_timeout_s,
                lexical=LexicalIndexCache(),
                reranker=reranker,
                verifier=make_chat_verifier(
                    settings.verifier,
                    embedder=settings.embedder,
                    llm=chat_llm,  # never the replay cache: it is for evaluation runs only (PRD §6)
                    llm_model=settings.llm_model,
                    thresholds=Thresholds(
                        supported=settings.verifier_supported_threshold,
                        misattributed=settings.verifier_misattributed_threshold,
                    ),
                ),
                multilingual_verifier=make_chat_multilingual_verifier(
                    settings.multilingual_verifier,
                    embedder=settings.embedder,
                    llm=chat_llm,
                    llm_model=settings.llm_model,
                    thresholds=Thresholds(
                        supported=settings.verifier_supported_threshold,
                        misattributed=settings.verifier_misattributed_threshold,
                    ),
                ),
                verify_timeout_s=settings.verifier_timeout_s,
            )
            app.state.passage_cap = None
            if settings.demo:
                # As a visitor's build chunks: they cannot choose other settings.
                chunker = chunker_spec(
                    FixedChunkerConfig(
                        chunk_tokens=settings.chunk_tokens,
                        overlap_tokens=settings.chunk_overlap_tokens,
                    )
                )
                app.state.passage_cap = PassageCap(
                    max_passages=settings.demo_max_passages_per_file,
                    day_limit=min(settings.demo_limit_passages),
                    chunker=chunker,
                    tokenizer=tokenizer,
                    embedder=embedder,
                )
            chat_setup = ChatSetup(pool, settings)
            app.state.chat_setup = chat_setup
            try:
                await index_builds.sweep_orphans()
            except Exception:  # DB may be down at boot; /health reports it
                logger.warning("startup sweep of orphaned index builds failed", exc_info=True)
            try:
                await chat_setup.ensure()  # sweep + default config (ADR-0031 §8)
            except (PoolTimeout, psycopg.Error):
                # Unreachable or unmigrated: /health reports it; retried on first conversation/send.
                logger.exception("database not ready at startup; chat setup deferred")
            warmup: asyncio.Task[None] | None = None
            if settings.warmup_enabled:
                warmup = asyncio.create_task(
                    warm_up(
                        embedder,
                        None if settings.llm_provider == "fake" else chat_llm,
                        settings.llm_model,
                        [
                            v
                            for v in (
                                app.state.engine_deps.verifier,
                                app.state.engine_deps.multilingual_verifier,
                            )
                            if v is not None
                        ],
                    )
                )
            sweeper: asyncio.Task[None] | None = None
            if settings.demo:
                lexical = app.state.engine_deps.lexical
                sweeper = asyncio.create_task(sweep_hourly(pool, lexical.discard))
            try:
                yield
            finally:
                if sweeper is not None:  # an interrupted deletion rolls back
                    sweeper.cancel()
                    await asyncio.wait([sweeper], timeout=1.0)
                if warmup is not None:
                    warmup.cancel()
                # Live answers are saved first: Docker kills the process 10 s after stop.
                await registry.shutdown(settings.generation_shutdown_grace_s)
                if warmup is not None:  # before the HTTP client and pool close
                    # Short: a model loading in a worker thread cannot be interrupted.
                    await asyncio.wait([warmup], timeout=1.0)
                await index_builds.shutdown()
        finally:
            if app.state.google is not None:
                app.state.google.close()
            for http_llm in http_llms:
                await http_llm.aclose()
            await pool.close()

    app = FastAPI(
        title="EvidenceRAG",
        version="0.1.0",
        lifespan=lifespan,
        dependencies=[Depends(authorize)],
        docs_url="/docs" if settings.expose_docs else None,
        redoc_url="/redoc" if settings.expose_docs else None,
        openapi_url="/openapi.json" if settings.expose_docs else None,
    )
    app.state.settings = settings
    app.state.trusted_networks = parse_networks(settings.trusted_proxies)
    parse_settings = settings
    app.state.quota = None
    if settings.demo:
        pages = min(settings.max_pdf_pages, settings.demo_max_pdf_pages)
        parse_settings = settings.model_copy(update={"max_pdf_pages": pages})
        app.state.quota = Quota(
            {
                "questions": settings.demo_limit_questions,
                "passages": settings.demo_limit_passages,
                "files": settings.demo_limit_files,
                "items": settings.demo_limit_items,
            },
            questions_per_min=settings.demo_questions_per_min,
        )
    app.state.parsers = (
        parser_registry.build_parsers(parse_settings) if parsers is None else parsers
    )
    app.state.parse_queue = ParseQueue()
    client_id = settings.google_client_id.strip()
    app.state.google = (
        GoogleSignIn(client_id, transport=google_transport) if settings.demo and client_id else None
    )
    register_error_handlers(app)
    # Last added is outermost: request IDs and logs cover the size-limit rejections too.
    if settings.demo:  # refused from the declared length, before the body is read
        megabytes = settings.demo_max_file_bytes / 1024 / 1024
        app.add_middleware(
            BodySizeLimitMiddleware,
            # One file plus the multipart framing.
            max_bytes=min(settings.max_request_bytes, settings.demo_max_file_bytes + 64 * 1024),
            code="too_long_for_demo",
            message=f"The demo takes files of at most {megabytes:g} MB.",
        )
    else:
        app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(
        AccessControlMiddleware,
        access_keys=access_keys,
        rates={
            "messages": Rate(settings.rate_limit_messages_per_min),
            "messages_global": Rate(settings.rate_limit_messages_global_per_min),
            "uploads": Rate(settings.rate_limit_uploads_per_min),
            "builds": Rate(settings.rate_limit_builds_per_min),
            "other": Rate(settings.rate_limit_other_per_min),
        },
        trusted_proxies=settings.trusted_proxies,
        rate_limit_enabled=settings.rate_limit_enabled,
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(ApiHardeningHeadersMiddleware)
    app.add_middleware(
        EnvelopeCORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "Last-Event-ID",
            VISITOR_HEADER,
        ],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(collections.router, prefix="/api/v1")
    app.include_router(index_builds.router, prefix="/api/v1")
    app.include_router(conversations.router, prefix="/api/v1")
    app.include_router(generations.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(runs.router, prefix="/api/v1")
    app.include_router(comparisons.router, prefix="/api/v1")
    app.include_router(evaluation.router, prefix="/api/v1")
    app.include_router(traces.router, prefix="/api/v1")
    app.include_router(pipeline_configs.router, prefix="/api/v1")
    app.include_router(my_data.router, prefix="/api/v1")
    app.include_router(login.router, prefix="/api/v1")
    return app
