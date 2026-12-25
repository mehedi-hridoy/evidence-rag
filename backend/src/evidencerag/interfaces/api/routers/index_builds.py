from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

from evidencerag.core.chunking.fixed import FixedChunkerConfig
from evidencerag.core.chunking.structure import StructureChunkerConfig
from evidencerag.domain.index_build import BuildStatus, IndexBuild
from evidencerag.interfaces.api.demo import meter
from evidencerag.interfaces.api.errors import ValidationFailed
from evidencerag.interfaces.api.schemas import (
    IndexBuildListOut,
    IndexBuildOut,
    SimilaritiesOut,
    SimilaritiesRequest,
    StartIndexBuildRequest,
)
from evidencerag.services import similarity_map
from evidencerag.services.chunkers import chunker_spec
from evidencerag.services.index_build_jobs import BuildView, IndexBuildJobs

router = APIRouter()


# Exception texts and a provider's replies never reach the page.
BUILD_FAILED = "The files could not be prepared for questions. Try again in a few minutes."


def _error(build: IndexBuild) -> tuple[Literal["daily_limit", "failed"] | None, str | None]:
    if build.status is not BuildStatus.FAILED:
        return None, None
    if build.error_message is None:
        return "failed", BUILD_FAILED
    return "daily_limit", build.error_message  # the only reason whose message is stored


def _out(build: IndexBuild, *, active: bool) -> IndexBuildOut:
    error_code, error = _error(build)
    return IndexBuildOut(
        id=build.id,
        collection_id=build.collection_id,
        status=build.status.value,
        chunker_config=build.chunker_config,
        embed_model=build.embed_model,
        embed_revision=build.embed_revision,
        active=active,
        created_at=build.created_at,
        finished_at=build.finished_at,
        error_code=error_code,
        error=error,
    )


def _view_out(view: BuildView) -> IndexBuildOut:
    return _out(view.build, active=view.active)


def _jobs(request: Request) -> IndexBuildJobs:
    jobs: IndexBuildJobs = request.app.state.index_builds
    return jobs


@router.post("/collections/{collection_id}/index-builds", status_code=202)
async def start_index_build(
    collection_id: UUID, request: Request, body: StartIndexBuildRequest | None = None
) -> IndexBuildOut:
    settings = request.app.state.settings
    body = body or StartIndexBuildRequest()
    try:
        config_cls = StructureChunkerConfig if body.chunker == "structure" else FixedChunkerConfig
        config = config_cls(
            chunk_tokens=body.chunk_tokens or settings.chunk_tokens,
            overlap_tokens=(
                body.overlap_tokens
                if body.overlap_tokens is not None
                else settings.chunk_overlap_tokens
            ),
        )
        chunker_spec(config)  # validates the config
    except ValueError as exc:  # invalid chunker config
        raise ValidationFailed(f"Invalid request: {exc}") from exc
    view = await _jobs(request).start(collection_id, config, meter=meter(request))
    # 'building' (or the existing build's status when this identity was already built).
    return _view_out(view)


@router.get("/collections/{collection_id}/index-builds")
async def list_index_builds(
    collection_id: UUID,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> IndexBuildListOut:
    views = await _jobs(request).list_builds(collection_id, limit=limit)
    return IndexBuildListOut(items=[_view_out(v) for v in views])


@router.get("/index-builds/{build_id}")
async def get_index_build(build_id: UUID, request: Request) -> IndexBuildOut:
    return _view_out(await _jobs(request).get_build(build_id))


@router.post("/index-builds/{build_id}/similarities")
async def post_similarities(
    build_id: UUID, request: Request, body: SimilaritiesRequest
) -> SimilaritiesOut:
    if not body.query.strip() or "\x00" in body.query:
        raise ValidationFailed("Invalid request: body.query")
    return SimilaritiesOut.model_validate(
        await similarity_map.similarities(
            request.app.state.pool,
            request.app.state.engine_deps.query_embedder,
            build_id,
            body.query,
        )
    )
