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
