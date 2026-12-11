from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI

from evidencerag.adapters.parsers.markdown import parse as parse_markdown
from evidencerag.adapters.storage.db import create_pool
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
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.pool = create_pool(settings.database_url)
        await app.state.pool.open(wait=False)
        yield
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
