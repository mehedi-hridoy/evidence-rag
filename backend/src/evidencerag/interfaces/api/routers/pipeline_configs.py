from fastapi import APIRouter, Request, Response

from evidencerag.interfaces.api.schemas import (
    CreatePipelineConfigRequest,
    PipelineConfigListOut,
    PipelineConfigOut,
)
from evidencerag.services import run_reports

router = APIRouter()


@router.get("/pipeline-configs")
async def list_pipeline_configs(request: Request) -> PipelineConfigListOut:
    items = await run_reports.list_pipeline_configs(request.app.state.pool)
    return PipelineConfigListOut.model_validate({"items": items})


@router.post("/pipeline-configs", status_code=201)
async def create_pipeline_config(
    body: CreatePipelineConfigRequest, request: Request, response: Response
) -> PipelineConfigOut:
    config, created = await run_reports.create_pipeline_config(
        request.app.state.pool, name=body.name, body=body.body
    )
    response.status_code = 201 if created else 200
    return PipelineConfigOut.model_validate(config)
