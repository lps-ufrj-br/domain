from __future__ import annotations


class DomainServiceError(Exception):
    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, detail: str, *, status_code: int | None = None, error_code: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code


class InvalidRecordError(DomainServiceError):
    status_code = 400
    error_code = "INVALID_RECORD"


class EmptyDraftError(DomainServiceError):
    status_code = 400
    error_code = "EMPTY_DRAFT"


class UnauthorizedError(DomainServiceError):
    status_code = 401
    error_code = "UNAUTHORIZED"


class ZoneNotFoundError(DomainServiceError):
    status_code = 404
    error_code = "ZONE_NOT_FOUND"


class RecordNotFoundError(DomainServiceError):
    status_code = 404
    error_code = "RECORD_NOT_FOUND"


class RevisionNotFoundError(DomainServiceError):
    status_code = 404
    error_code = "REVISION_NOT_FOUND"


class RecordAlreadyExistsError(DomainServiceError):
    status_code = 409
    error_code = "RECORD_ALREADY_EXISTS"


class ZoneValidationError(DomainServiceError):
    status_code = 422
    error_code = "ZONE_VALIDATION_ERROR"


class BindReloadError(DomainServiceError):
    status_code = 500
    error_code = "BIND_RELOAD_ERROR"


class BindUnavailableError(DomainServiceError):
    status_code = 503
    error_code = "BIND_UNAVAILABLE"
