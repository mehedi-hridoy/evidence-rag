from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException

from evidencerag.services.errors import (
    BuildInProgress,
    BuildNotFound,
    BuildNotReady,
    Busy,
    CollectionEmpty,
    CollectionNotEmpty,
    CollectionNotFound,
    CollectionNotIndexed,
    Conflict,
    ConversationNotFound,
    DailyLimit,
    DocumentInUse,
    DocumentNotFound,
    GenerationInProgress,
    GenerationNotFound,
    GenerationNotLive,
    IdempotencyKeyReused,
    IndexBuildFailed,
    IndexIncompatible,
    InvalidInput,
    InvalidPipelineConfig,
    LegacyBanglaEncoding,
    MessageNotFound,
    NothingToCompare,
    ParseFailed,
    ParserUnavailable,
    PipelineConfigNotFound,
    RateLimited,
    RunNotFound,
    RunsNotComparable,
    ServiceError,
    TooLongForDemo,
    TraceNotFound,
    TraceNotPromotable,
    UnsupportedMediaType,
    UploadAbandoned,
    UploadTimedOut,
)


def envelope(code: str, message: str, retryable: bool = False) -> dict[str, dict[str, object]]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


class AppError(Exception):
    status_code = 500
    code = "internal_error"
    retryable = False

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ServiceUnavailable(AppError):
    status_code = 503
    code = "service_unavailable"
    retryable = True


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_error"


class VisitorRequired(AppError):
    status_code = 401
    code = "visitor_required"


class LoginFailed(AppError):
    status_code = 401
    code = "login_failed"


class LoginExpired(AppError):
    status_code = 401
    code = "login_expired"


class SamplesReadOnly(AppError):
    status_code = 403
    code = "samples_read_only"


class PayloadTooLarge(AppError):
    status_code = 413
    code = "payload_too_large"


_SERVICE_STATUS: dict[type[ServiceError], int] = {
    CollectionNotFound: 404,
    CollectionEmpty: 422,
    BuildNotFound: 404,
    BuildNotReady: 409,
    BuildInProgress: 409,
    IndexBuildFailed: 409,
    CollectionNotEmpty: 409,
    DocumentNotFound: 404,
    DocumentInUse: 409,
    UnsupportedMediaType: 415,
    ParseFailed: 422,
    LegacyBanglaEncoding: 422,
    ConversationNotFound: 404,
    MessageNotFound: 404,
    Conflict: 409,
    GenerationNotFound: 404,
    PipelineConfigNotFound: 404,
    GenerationInProgress: 409,
    CollectionNotIndexed: 409,
    IndexIncompatible: 409,
    IdempotencyKeyReused: 409,
    GenerationNotLive: 409,
    InvalidInput: 422,
    RunNotFound: 404,
    TraceNotFound: 404,
    RunsNotComparable: 409,
    NothingToCompare: 422,
    UploadAbandoned: 499,  # never received; keeps the access log honest
    TraceNotPromotable: 422,
    TooLongForDemo: 413,
    InvalidPipelineConfig: 422,
}

_HTTP_CODES = {
    404: "not_found",
    405: "method_not_allowed",
    411: "length_required",
    413: "payload_too_large",
}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code, content=envelope(exc.code, exc.message, exc.retryable)
        )

    @app.exception_handler(ServiceError)
    async def handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
        if isinstance(exc, Busy):
            return JSONResponse(
                status_code=503,
                content=envelope(exc.code, exc.message, True),
                headers={"Retry-After": str(exc.retry_after_s)},
            )
        if isinstance(exc, DailyLimit | RateLimited):
            return JSONResponse(
                status_code=429,
                content=envelope(exc.code, exc.message, isinstance(exc, RateLimited)),
                headers={"Retry-After": str(exc.retry_after_s)},
            )
        if isinstance(exc, ParserUnavailable | UploadTimedOut):
            return JSONResponse(status_code=503, content=envelope(exc.code, exc.message, True))
        status = _SERVICE_STATUS.get(type(exc), 500)
        return JSONResponse(status_code=status, content=envelope(exc.code, exc.message))

    @app.exception_handler(PoolTimeout)
    async def handle_pool_timeout(request: Request, exc: PoolTimeout) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content=envelope("service_unavailable", "Database is busy; retry shortly", True),
            headers={"Retry-After": "1"},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Name the offending fields and error types only; never echo the submitted input.
        problems = "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])} ({err['type']})" for err in exc.errors()
        )
        return JSONResponse(
            status_code=422, content=envelope("validation_error", f"Invalid request: {problems}")
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        return JSONResponse(
            status_code=exc.status_code,
            content=envelope(code, str(exc.detail)),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # Details were logged by RequestIdMiddleware; nothing internal goes to the client.
        # This handler runs outside the middleware, so read the ID from request state.
        request_id = getattr(request.state, "request_id", None)
        headers = {"X-Request-ID": request_id} if request_id else None
        return JSONResponse(
            status_code=500,
            content=envelope("internal_error", "Internal server error"),
            headers=headers,
        )
