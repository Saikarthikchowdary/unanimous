"""Errors the service layer raises. They say WHAT went wrong in application terms; the API turns
them into HTTP answers (api/errors.py) and later the agents turn them into sentences."""


class ServiceError(Exception):
    code = "error"

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.message = message
        self.details = details


class NotFound(ServiceError):
    """No such thing - or a thing the caller is not allowed to know exists (same answer on purpose)."""
    code = "not_found"


class InvalidInput(ServiceError):
    code = "invalid_input"


class Conflict(ServiceError):
    """Someone else changed the same field(s) since the caller read the record."""
    code = "conflict"


class PreconditionFailed(ServiceError):
    """The caller's copy is out of date (version / ETag no longer matches)."""
    code = "precondition_failed"


class PreconditionRequired(ServiceError):
    """A change to an existing thing must say which version the caller saw."""
    code = "precondition_required"
