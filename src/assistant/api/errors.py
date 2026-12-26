"""One error shape for the whole API, and nothing internal ever leaks into it.

Every error answer looks like:

    {"error": {"code": "not_found", "message": "...", "details": {...}, "request_id": "..."}}

* code: stable and machine-readable (scripts can branch on it); message: for people.
* request_id: the same id is in the X-Request-ID header and in the observability record, so a
  user's report can be matched to what the server did.
* A crash (500) says only "internal error" plus the request id; the details go to the log.
* Validation errors name the field and the problem, but never echo the value that was sent
  (it could be a secret pasted into the wrong field).
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from assistant.services.errors import (
    Conflict, InvalidInput, KnowledgeUnavailable, LLMRequestRejected, LLMUnavailable, NotFound, PreconditionFailed,
    PreconditionRequired, ServiceError, BlockedByRule, NeedsApproval,
)

STATUS_FOR = {NotFound: 404, InvalidInput: 422, Conflict: 409, PreconditionFailed: 412, PreconditionRequired: 428,
              LLMUnavailable: 503, LLMRequestRejected: 502, KnowledgeUnavailable: 503,
              BlockedByRule: 403, NeedsApproval: 409}
CODE_FOR_STATUS = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
                   405: "method_not_allowed", 409: "conflict", 412: "precondition_failed",
                   413: "payload_too_large", 415: "unsupported_media_type", 422: "validation_error",
                   428: "precondition_required", 429: "rate_limited", 500: "internal_error",
                   502: "bad_gateway", 503: "unavailable"}


class ApiError(Exception):
    """An error raised by the API layer itself (auth, limits, headers)."""

    def __init__(self, status: int, code: str, message: str, headers: dict | None = None, **details):
        super().__init__(message)
        self.status, self.code, self.message, self.headers, self.details = status, code, message, headers, details


def request_id_of(request_or_scope) -> str | None:
    scope = request_or_scope if isinstance(request_or_scope, dict) else request_or_scope.scope
    return scope.get("state", {}).get("request_id")


def error_body(code: str, message: str, request_id: str | None, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}, "request_id": request_id}}


def error_response(request, status: int, code: str, message: str, details=None, headers=None) -> JSONResponse:
    return JSONResponse(error_body(code, message, request_id_of(request), details), status_code=status,
                        headers=headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        status = next((s for cls, s in STATUS_FOR.items() if isinstance(exc, cls)), 400)
        return error_response(request, status, exc.code, exc.message, exc.details)

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        return error_response(request, exc.status, exc.code, exc.message, exc.details, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        problems = [{"field": ".".join(str(part) for part in e["loc"]), "problem": e["msg"]} for e in exc.errors()]
        return error_response(request, 422, "validation_error", "the request is not valid", {"problems": problems})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = CODE_FOR_STATUS.get(exc.status_code, "error")
        message = exc.detail if isinstance(exc.detail, str) else code.replace("_", " ")
        return error_response(request, exc.status_code, code, message, headers=getattr(exc, "headers", None))
