import base64
import binascii
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from evidencerag.interfaces.api.cursor import InvalidCursor, decode_keyset, encode_keyset
from evidencerag.interfaces.api.errors import ValidationFailed
from evidencerag.interfaces.api.schemas import RunDetailOut, RunItemListOut, RunListOut
from evidencerag.services import run_reports

router = APIRouter()

Budget = Annotated[int, Query()]
Theta = Annotated[float, Query()]


def _encode_text(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode("ascii").rstrip("=")


def _decode_text(cursor: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("utf-8")
    except (binascii.Error, ValueError) as exc:
        raise ValidationFailed("Invalid request: query.cursor (invalid_cursor)") from exc
    if "\x00" in raw or _encode_text(raw) != cursor:
        raise ValidationFailed("Invalid request: query.cursor (invalid_cursor)")
    return raw


@router.get("/runs")
async def list_runs(
    request: Request,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> RunListOut:
    try:
        after = decode_keyset(cursor) if cursor is not None else None
    except InvalidCursor as exc:
        raise ValidationFailed("Invalid request: query.cursor (invalid_cursor)") from exc
    items, nxt = await run_reports.list_runs(request.app.state.pool, after=after, limit=limit)
    return RunListOut.model_validate(
        {"items": items, "next_cursor": None if nxt is None else encode_keyset(*nxt)}
    )


@router.get("/runs/{run_id}")
async def get_run(
    run_id: UUID, request: Request, budget: Budget = 2000, theta: Theta = 0.5
) -> RunDetailOut:
    detail = await run_reports.get_run_detail(
        request.app.state.pool, run_id, budget=budget, theta=theta
    )
    return RunDetailOut.model_validate(detail)


@router.get("/runs/{run_id}/items")
async def list_run_items(
    run_id: UUID,
    request: Request,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    budget: Budget = 2000,
    theta: Theta = 0.5,
) -> RunItemListOut:
    after = _decode_text(cursor) if cursor is not None else None
    items, nxt = await run_reports.list_run_items(
        request.app.state.pool, run_id, after=after, limit=limit, budget=budget, theta=theta
    )
    return RunItemListOut.model_validate(
        {"items": items, "next_cursor": None if nxt is None else _encode_text(nxt)}
    )
