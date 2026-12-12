from uuid import UUID

from fastapi import APIRouter, Request

from evidencerag.interfaces.api.schemas import ComparisonOut
from evidencerag.services import compare

router = APIRouter()


@router.get("/comparisons")
async def get_comparison(
    request: Request,
    a: UUID,
    b: UUID,
    metric: str = "recall_at_budget",
    budget: int = 2000,
    theta: float = 0.5,
) -> ComparisonOut:
    result = await compare.compare_runs(
        request.app.state.pool, a, b, metric=metric, budget=budget, theta=theta
    )
    return ComparisonOut.model_validate(result)
