from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.adapters.parsers.markdown import parse as parse_markdown
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.storage.llm_cache import PgLLMCacheStore
from evidencerag.core.llm import LLMClient
from evidencerag.domain.document import Parser
from evidencerag.interfaces.api.errors import register_error_handlers
from evidencerag.interfaces.api.middleware import BodySizeLimitMiddleware, RequestIdMiddleware
from evidencerag.interfaces.api.routers import collections, health
from evidencerag.observability import configure_logging
from evidencerag.settings import Settings

# Keyed by lowercase suffix, e.g. ".md".
PARSERS: Mapping[str, Parser] = {".md": parse_markdown}


def create_app(
    settings: Settings | None = None, parsers: Mapping[str, Parser] | None = None
) -> FastAPI:
    settings = settings or Settings()
    if settings.llm_provider == "openai" and not settings.llm_api_key.get_secret_value():
        raise RuntimeError("EVIDENCERAG_LLM_PROVIDER=openai requires EVIDENCERAG_LLM_API_KEY")
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.pool = create_pool(settings.database_url)
        await app.state.pool.open(wait=False)
        llm: LLMClient
        http_llm: OpenAICompatClient | None = None
        if settings.llm_provider == "openai":
            price = None
            if settings.llm_price_in_per_mtok is not None and (
                settings.llm_price_out_per_mtok is not None
            ):
                price = (settings.llm_price_in_per_mtok, settings.llm_price_out_per_mtok)
            http_llm = OpenAICompatClient(
                settings.llm_base_url,
                settings.llm_api_key.get_secret_value(),
                first_token_timeout_s=settings.llm_first_token_timeout_s,
                price_per_mtok=price,
            )
            llm = http_llm
            # Replay cache is for evaluation runs only (PRD §6/§7); chat never uses it.
            app.state.cached_llm = CachedLLMClient(
                http_llm,
                PgLLMCacheStore(app.state.pool),
                namespace=f"openai:{settings.llm_base_url}",
            )
        else:
            llm = FakeLLMClient(delay_s=settings.llm_fake_delay_s)
            app.state.cached_llm = llm
        app.state.llm = llm
        yield
        if http_llm is not None:
            await http_llm.aclose()
        await app.state.pool.close()

    app = FastAPI(title="EvidenceRAG", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.parsers = PARSERS if parsers is None else parsers
    register_error_handlers(app)
    # Last added is outermost: request IDs and logs cover the size-limit rejections too.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(collections.router, prefix="/api/v1")
    return app
