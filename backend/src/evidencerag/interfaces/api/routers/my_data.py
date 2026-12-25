from fastapi import APIRouter, Request, Response
from starlette.exceptions import HTTPException

from evidencerag.services import sweep

router = APIRouter()


@router.delete("/my-data", status_code=204)
async def delete_my_data(request: Request) -> Response:
    """Public demo only (ADR-0069 §7): the caller's files and chats disappear now and are deleted
    at the next sweep. Outside demo mode there is no such thing: 404."""
    if request.state.visitor is None:
        raise HTTPException(404, "Not Found")
    state = request.app.state
    await sweep.erase(state.pool, state.registry, state.index_builds, request.state.visitor)
    return Response(status_code=204)
