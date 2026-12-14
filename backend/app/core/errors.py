"""Domain-level exceptions, translated to HTTP responses by the API layer."""

from __future__ import annotations


class AuroraError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, **details: object) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFound(AuroraError):
    status_code = 404
    code = "not_found"


class Forbidden(AuroraError):
    status_code = 403
    code = "forbidden"


class NoAccount(AuroraError):
    """Signed in with the company, but there is no AURORA account to go with it."""

    status_code = 403
    code = "no_account"


class Unauthenticated(AuroraError):
    status_code = 401
    code = "unauthenticated"


class Conflict(AuroraError):
    status_code = 409
    code = "conflict"


class InvalidState(AuroraError):
    status_code = 409
    code = "invalid_state"


class UnknownPosition(AuroraError):
    """A client's place in a list of changes that this database never handed out."""

    status_code = 409
    code = "unknown_position"


class ValidationFailed(AuroraError):
    status_code = 422
    code = "validation_failed"


class UnsupportedFile(AuroraError):
    status_code = 415
    code = "unsupported_file"


class TooManyRequests(AuroraError):
    """Refused for now; `retry_after_seconds` becomes the Retry-After header."""

    status_code = 429
    code = "too_many_requests"


class DatabaseUnavailable(AuroraError):
    status_code = 503
    code = "database_unavailable"


class ProviderUnavailable(AuroraError):
    """The company's sign-in provider can't be reached, or is set up wrong."""

    status_code = 503
    code = "provider_unavailable"


class Overloaded(AuroraError):
    """Too many requests at once; `retry_after_seconds` becomes the Retry-After header."""

    status_code = 503
    code = "overloaded"


class FileTooLarge(AuroraError):
    status_code = 413
    code = "file_too_large"
