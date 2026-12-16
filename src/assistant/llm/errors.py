"""What went wrong with a model call, in one word (the "kind"), and the gateway's own errors.

The kind decides what the gateway does next (settings llm_retry_on and llm_fallback_on):

  timeout, rate_limit, overloaded, server_error, connection, bad_response  -> usually passes: retry
  credit, auth, no_key       -> this PROVIDER is unusable right now: skip all its models
  model_not_found, refusal   -> this model will not do: try the next one
  bad_request                -> our request is wrong: another model would refuse it too, stop
  unknown                    -> anything else
"""

import socket

from assistant.redact import redact_text

PROVIDER_WIDE = {"credit", "auth", "no_key"}

_BY_STATUS = {400: "bad_request", 401: "auth", 402: "credit", 403: "auth", 404: "model_not_found",
              408: "timeout", 413: "bad_request", 429: "rate_limit", 500: "server_error", 502: "server_error",
              503: "overloaded", 504: "timeout", 529: "overloaded"}
_CREDIT_WORDS = ("credit balance", "billing", "spend limit", "insufficient_quota", "quota", "payment")


class BadResponse(Exception):
    """The model answered, but not with something we can use (empty, broken tool call...)."""
    kind = "bad_response"


class Refusal(Exception):
    """The model declined to answer (stop_reason "refusal")."""
    kind = "refusal"


class NoKey(Exception):
    kind = "no_key"


class ProviderUnavailable(Exception):
    """The provider's package is not installed, or it is switched off."""
    kind = "unknown"


class StreamCut(Exception):
    """A streamed answer broke off after part of it had already been shown."""
    kind = "stream_cut"


def _status_of(exc) -> int | None:
    for holder in (exc, getattr(exc, "response", None)):
        status = getattr(holder, "status_code", None)
        if isinstance(status, int):
            return status
    return None


def classify(exc: BaseException) -> str:
    """The kind of failure. Works for Anthropic's errors and, by status code, for other providers."""
    kind = getattr(exc, "kind", None)
    if isinstance(kind, str):
        return kind
    name = type(exc).__name__
    text = str(exc).lower()
    if isinstance(exc, (TimeoutError, socket.timeout)) or "Timeout" in name or "DeadlineExceeded" in name:
        return "timeout"
    if "SpendLimit" in name or "PaymentRequired" in name:
        return "credit"
    status = _status_of(exc)
    if status in (400, 403) and any(word in text for word in _CREDIT_WORDS):
        return "credit"
    if "RateLimit" in name:
        return "rate_limit"
    if "Overloaded" in name:
        return "overloaded"
    if "Authentication" in name or "PermissionDenied" in name:
        return "auth"
    if "NotFound" in name:
        return "model_not_found"
    if "Connection" in name or isinstance(exc, ConnectionError):
        return "connection"
    if status is not None:
        return _BY_STATUS.get(status, "server_error" if status >= 500 else "bad_request" if status < 500 else "unknown")
    if "InternalServer" in name or "ServiceUnavailable" in name:
        return "server_error"
    return "unknown"


def retry_after_seconds(exc: BaseException) -> float | None:
    """The provider's own "try again in N seconds", if it said so (Retry-After header)."""
    value = getattr(exc, "retry_after", None)
    if value is None:
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None) or {}
        try:
            value = headers.get("retry-after")
        except AttributeError:
            value = None
    try:
        return max(0.0, float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def describe(exc: BaseException) -> str:
    """A short, safe description of an error (secrets masked, length limited)."""
    text = f"{type(exc).__name__}: {exc}"
    return redact_text(text)[:500]


class GatewayError(Exception):
    """Base of the gateway's own errors; `tried` lists every attempt (model, kind, error)."""

    code = "llm_error"

    def __init__(self, message: str, tried: list[dict], request_id: str | None = None):
        super().__init__(message)
        self.message = message
        self.tried = tried
        self.request_id = request_id


class AllModelsFailed(GatewayError):
    """Every retry and every fallback has been used up."""
    code = "llm_unavailable"


class StoppedByUser(GatewayError):
    """The user stopped the request (e.g. closed the answer stream)."""
    code = "llm_stopped"


class RequestRejected(GatewayError):
    """A failure that another try would not fix (e.g. the request itself is invalid)."""
    code = "llm_request_rejected"


def explain_exhausted(tried: list[dict]) -> str:
    """One sentence a person can act on, from the list of tries."""
    kinds = {t["error_kind"] for t in tried if t.get("error_kind")}
    models = list(dict.fromkeys(t["model"] for t in tried))
    hint = ""
    if kinds == {"no_key"}:
        envs = sorted({t.get("key_env") for t in tried if t.get("key_env")})
        hint = f" The API key is missing: set {', '.join(envs) or 'the provider key'} in your .env file."
    elif kinds <= {"credit"}:
        hint = " Your provider account has run out of credit; add credit or switch provider."
    elif kinds <= {"auth"}:
        hint = " The API key was refused; check it in your .env file."
    elif kinds <= {"connection"}:
        hint = " The provider could not be reached: are you offline? Your conversations can still be read."
    elif "rate_limit" in kinds:
        hint = " The provider is limiting how often you can ask; wait a minute and try again."
    return (f"No model could answer after {len(tried)} tr{'y' if len(tried) == 1 else 'ies'} on "
            f"{len(models)} model(s) ({', '.join(models)}); failures: {', '.join(sorted(kinds)) or 'none'}.{hint}")
