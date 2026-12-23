from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request

from evidencerag.interfaces.api.errors import ValidationFailed
from evidencerag.interfaces.api.schemas import PassageOut
from evidencerag.services import documents as documents_service

router = APIRouter()

MAX_OFFSET = 2**31 - 1


@router.get("/documents/{document_id}/passages")
async def get_passage(
    document_id: UUID,
    request: Request,
    start: Annotated[int, Query(ge=0, le=MAX_OFFSET)],
    end: Annotated[int, Query(ge=0, le=MAX_OFFSET)],
    context: Annotated[int, Query(ge=0, le=2000)] = 200,
) -> PassageOut:
    if end < start:
        raise ValidationFailed("Invalid request: query.end (before_start)")
    p = await documents_service.get_passage(
        request.app.state.pool, document_id, start, end, context
    )
    return PassageOut(
        document_id=p.document_id,
        filename=p.filename,
        start=p.start,
        end=p.end,
        text=p.text,
        before=p.before,
        after=p.after,
    )
