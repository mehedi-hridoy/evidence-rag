import psycopg
from fastapi import APIRouter, Request
from psycopg_pool import PoolTimeout

from evidencerag.adapters.storage.db import ping
from evidencerag.interfaces.api.errors import ServiceUnavailable

router = APIRouter()


@router.get("/alive")
async def alive() -> dict[str, str]:
    """The process answers. No database: a caller every few minutes must not keep it awake."""
    return {"status": "ok"}


@router.get("/health")
async def health(request: Request) -> dict[str, str | bool | None]:
    try:
        await ping(request.app.state.pool, request.app.state.settings.db_timeout_s)
    except (PoolTimeout, psycopg.OperationalError) as exc:
        raise ServiceUnavailable("Database is unreachable") from exc
    demo: bool = request.app.state.settings.demo
    google = request.app.state.google
    return {
        "status": "ok",
        "database": "ok",
        "demo": demo,
        # Public by design: the page needs it to draw Google's button.
        "google_client_id": None if google is None else google.client_id,
    }
