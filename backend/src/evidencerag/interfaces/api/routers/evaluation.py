from fastapi import APIRouter, Request

from evidencerag.interfaces.api.schemas import EvaluationSummaryOut
from evidencerag.services import evaluation_summary

router = APIRouter()


@router.get("/evaluation/summary")
async def get_summary(request: Request, budget: int = 1000) -> EvaluationSummaryOut:
    return EvaluationSummaryOut.model_validate(
        await evaluation_summary.evaluation_summary(request.app.state.pool, budget=budget)
    )
