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


# ---- M5: models and the LLM gateway ----

class ModelUnavailable(InvalidInput):
    """The model asked for cannot be used: unknown, switched off, its provider off, not installed, no key."""
    code = "model_unavailable"


class ConfirmationRequired(Conflict):
    """The change is allowed but notable (a stronger or dearer model): send it again with confirm=true."""
    code = "confirmation_required"


class InUse(Conflict):
    code = "in_use"


class LLMUnavailable(ServiceError):
    """Every retry and fallback was used up. details["tried"] lists every attempt."""
    code = "llm_unavailable"


class LLMRequestRejected(ServiceError):
    """The provider refused the request itself; trying again or elsewhere would not help."""
    code = "llm_request_rejected"


# ---- M6: documents ----

class KnowledgeUnavailable(ServiceError):
    """Document search cannot run: the local models are not on this computer yet (the message says how)."""
    code = "knowledge_unavailable"


class BlockedByRule(ServiceError):
    """UI M8: a rule says this may not be done."""
    code = "blocked_by_rule"


class NeedsApproval(ServiceError):
    """UI M8: a rule says the user must approve this first; an approval is waiting."""
    code = "needs_approval"
