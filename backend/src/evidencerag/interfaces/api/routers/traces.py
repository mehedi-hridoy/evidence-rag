from uuid import UUID

from fastapi import APIRouter, Request, Response

from evidencerag.interfaces.api.schemas import GoldenDraftOut, TraceViewOut
from evidencerag.services import drafts, trace_view

router = APIRouter()


@router.get("/traces/{trace_id}")
async def get_trace(trace_id: UUID, request: Request) -> TraceViewOut:
    return TraceViewOut.model_validate(
        await trace_view.get_trace_view(request.app.state.pool, trace_id)
    )


@router.post(
    "/traces/{trace_id}/promote",
    status_code=201,
    responses={200: {"model": GoldenDraftOut, "description": "Draft already existed"}},
)
async def promote_trace(trace_id: UUID, request: Request, response: Response) -> GoldenDraftOut:
    draft, created = await drafts.promote_trace(request.app.state.pool, trace_id)
    response.status_code = 201 if created else 200
    return GoldenDraftOut.model_validate(draft)
