"""Errors raised by services. The API layer maps them to HTTP responses."""


class ServiceError(Exception):
    code = "service_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class CollectionNotFound(ServiceError):
    code = "collection_not_found"


class CollectionNotEmpty(ServiceError):
    code = "collection_not_empty"


class DocumentNotFound(ServiceError):
    code = "document_not_found"


class DocumentInUse(ServiceError):
    code = "document_in_use"


class UnsupportedMediaType(ServiceError):
    code = "unsupported_media_type"


class ParseFailed(ServiceError):
    code = "parse_failed"


class LegacyBanglaEncoding(ParseFailed):
    code = "legacy_bangla_encoding"


class CollectionEmpty(ServiceError):
    code = "collection_empty"


class IndexBuildFailed(ServiceError):
    code = "index_build_failed"


class BuildNotFound(ServiceError):
    code = "build_not_found"


class BuildNotReady(ServiceError):
    code = "build_not_ready"


class BuildInProgress(ServiceError):
    code = "build_in_progress"


class ConversationNotFound(ServiceError):
    code = "conversation_not_found"


class GenerationNotFound(ServiceError):
    code = "generation_not_found"


class PipelineConfigNotFound(ServiceError):
    code = "pipeline_config_not_found"


class GenerationInProgress(ServiceError):
    code = "generation_in_progress"


class CollectionNotIndexed(ServiceError):
    code = "collection_not_indexed"


class IndexIncompatible(ServiceError):
    code = "index_incompatible"


class IdempotencyKeyReused(ServiceError):
    code = "idempotency_key_reused"


class GenerationNotLive(ServiceError):
    code = "generation_not_live"


class InvalidInput(ServiceError):
    code = "validation_error"


class EngineError(Exception):
    """An unexpected failure inside answer_question (not an LLM error)."""


class ContextWindowExceeded(EngineError):
    """The evidence, question and reserved output do not fit ``llm_num_ctx`` (ADR-0047)."""

    code = "context_overflow"


class VerifierUnavailable(Exception):
    """The verifier timed out or raised (not a parse error: that is a ``VerifyResult``)."""


class RunNotFound(ServiceError):
    code = "run_not_found"


class RunMismatch(ServiceError):
    """A resume on different code, config, build or dataset is refused (ADR-0028 §6)."""

    code = "run_mismatch"


class CostCapExceeded(ServiceError):
    """The estimated uncached LLM calls of an answer run exceed the cap (ADR-0040 §6)."""

    code = "cost_cap_exceeded"


class RunBusy(ServiceError):
    code = "run_busy"


class InvalidPipelineConfig(ServiceError):
    code = "invalid_pipeline_config"


class GoldenEvidenceError(ServiceError):
    code = "golden_evidence_error"


class TraceNotFound(ServiceError):
    code = "trace_not_found"


class RunsNotComparable(ServiceError):
    """The runs differ in dataset, version, split or golden file hash (ADR-0036, ADR-0043)."""

    code = "runs_not_comparable"


class NothingToCompare(ServiceError):
    code = "nothing_to_compare"


class TraceNotPromotable(ServiceError):
    code = "trace_not_promotable"


class Busy(ServiceError):
    """The process is at its concurrent-generation cap; retry shortly (503, Retry-After)."""

    code = "busy"
    retry_after_s = 5


class UploadBusy(Busy):
    """Too many uploads are already being read (503 ``busy``); nothing was stored."""

    retry_after_s = 15


class DailyLimit(ServiceError):
    """A daily allowance of the public demo is used up (429, Retry-After); nothing was done."""

    code = "daily_limit"

    def __init__(self, message: str, *, retry_after_s: int) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class RateLimited(ServiceError):
    """Too many requests this minute (429, Retry-After)."""

    code = "rate_limited"

    def __init__(self, message: str, *, retry_after_s: int) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class TooLongForDemo(ServiceError):
    """The upload is bigger than the demo takes (413); nothing was stored."""

    code = "too_long_for_demo"


class ParserUnavailable(ServiceError):
    """The file reader failed to start or died: the server's fault, not the file's (503)."""

    code = "parser_unavailable"


class UploadTimedOut(ServiceError):
    """The files were not all read within the request's deadline (503); nothing was stored."""

    code = "upload_timeout"


class UploadAbandoned(ServiceError):
    """The client left before its files were read; nothing was stored."""

    code = "upload_abandoned"


class MessageNotFound(ServiceError):
    code = "message_not_found"


class Conflict(ServiceError):
    """The request is valid but not allowed in the current state (e.g. not the last answer)."""

    code = "conflict"


class JudgeRefused(ServiceError):
    """A judge run that must not start: same model family as the generator, no stored answers."""

    code = "judge_refused"
