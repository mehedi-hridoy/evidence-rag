from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse

from evidencerag.interfaces.api import sse
from evidencerag.interfaces.api.errors import ValidationFailed
from evidencerag.interfaces.api.schemas import CancelOut
from evidencerag.services.errors import GenerationNotFound, GenerationNotLive
from evidencerag.services.generations import terminal_event_from_db

router = APIRouter()


def _parse_last_event_id(raw: str | None) -> int:
    if raw is None or raw == "":
        return 0
    if not raw.isascii() or not raw.isdigit() or len(raw) > 9:
        raise ValidationFailed("Invalid request: header.Last-Event-ID (invalid_event_id)")
    return int(raw)


@router.get("/generations/{generation_id}/events")
async def events(
    generation_id: UUID,
    request: Request,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    after = _parse_last_event_id(last_event_id)
    state = request.app.state
    live = state.registry.subscribe(generation_id, after)
    if live is not None:
        source = live
    else:
        # Not live: the terminal state was committed before the task left the registry.
        async with state.pool.connection() as conn:
            found = await terminal_event_from_db(conn, generation_id)
        if found is None:
            raise GenerationNotFound(f"Generation {generation_id} not found")
        generation, event = found
        if event is None:
            raise GenerationNotLive("The generation is not running on this server")
        seq = generation.last_event_seq or after + 1  # swept rows have no recorded seq
        source = sse.single(seq, event) if after < seq else sse.empty()
    return StreamingResponse(
        sse.event_stream(source, state.settings.sse_heartbeat_s),
        media_type="text/event-stream",
        headers=sse.HEADERS,
    )


@router.post("/generations/{generation_id}/cancel")
async def cancel(generation_id: UUID, request: Request) -> CancelOut:
    state = request.app.state
    status = await state.registry.cancel(generation_id)
    if status is not None:
        return CancelOut(generation_id=generation_id, status=status.value)
    async with state.pool.connection() as conn:
        found = await terminal_event_from_db(conn, generation_id)
    if found is None:
        raise GenerationNotFound(f"Generation {generation_id} not found")
    generation, _ = found
    if not generation.status.terminal:
        raise GenerationNotLive("The generation is not running on this server")
    return CancelOut(generation_id=generation_id, status=generation.status.value)
