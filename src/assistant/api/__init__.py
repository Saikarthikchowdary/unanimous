"""The local HTTP API (FastAPI). It only translates HTTP to service calls; the rules live in
assistant/services. Build it with create_app(); run it with `assistant serve`.

What happens to every request, outermost first:
1. observe   - gives it a request id, checks the Host is local, applies the rate limit, and records
               it in the M1 observability system (run id, timestamp, duration, route, status).
2. size      - refuses bodies over max_request_kb (413) before reading them.
3. FastAPI   - token check (401), input validation (422), the route, the service, error mapping.
"""

import logging
import time
import uuid
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from assistant import observability
from assistant.api import errors, versions
from assistant.api.docs_page import DOCS_CSP, DOCS_HTML
from assistant.api.routes.background import build_background_router
from assistant.api.routes.llm import build_llm_router
from assistant.api.routes.knowledge import build_knowledge_router
from assistant.api.routes.workflows import build_workflow_router
from assistant.api.routes.system import API_VERSION, build_system_router
from assistant.api.routes.trust import build_trust_router
from assistant.api.routes.v import build_router
from assistant.api.security import BodySizeLimit, RateLimiter, host_is_local, raise_if_rate_limited
from assistant.api.streams import install_websocket
from assistant.services.container import Services

logger = logging.getLogger(__name__)

API_DESCRIPTION = """Local API of the desktop assistant. Runs only on this computer.

* **Token:** send `Authorization: Bearer <ASSISTANT_API_TOKEN>` (from your `.env`).
* **Changing records:** read it first, then send its `ETag` back as `If-Match`.
* **Safe retries:** add an `Idempotency-Key` header to writes.
* **Versions:** `/api/v2` is current; `/api/v1` is deprecated (see the `Sunset` header).
* **Errors:** always `{"error": {"code", "message", "details", "request_id"}}`.
* **Live updates (M4):** `GET /api/v2/activity` for the picture now, then `GET /api/v2/feed`
  (Server-Sent Events) or the WebSocket `/api/v2/ws` for everything that changes.
* **Assistants (M5):** `POST /api/v2/assistants/{name}/chat` (general, personal, calendar, tasks).
  Every model call goes through one gateway; see `/api/v2/llm/*` for models, prices and usage.
  API keys are never shown: providers only say whether a key is set.
* **Documents (M6):** `/api/v2/knowledge/*` - choose folders to index (a background job), search them
  (keyword + meaning, re-ranked, every rank explained), contradictions, index health, quality score.
  Ask with `POST /api/v2/assistants/documents|research|tables/chat`: replies list their sources.
* **Multi-step assistants (M7):** `POST /api/v2/runs` (meeting, presentation, email) runs in the
  background; follow it on the feed (topic `run`); examine, resume, replay, branch and compare runs.
  `/api/v2/meetings`, `/api/v2/commitments`; long-term memory with "why": `/api/v2/memories/*`.
"""


def create_app(services: Services, settings_provider, api_token: str, settings_store=None) -> FastAPI:
    """services: from build_services(). settings_provider: a function returning the current settings
    (so live settings such as the rate limit apply without a restart). api_token: the one token.
    settings_store: the SettingsStore behind GET/PATCH /settings (default: the global one)."""
    if not api_token or len(api_token) < 16:
        raise ValueError("the API token must be at least 16 characters")

    app = FastAPI(title="Local Assistant API", version=API_VERSION, description=API_DESCRIPTION,
                  docs_url=None, redoc_url=None)          # our own /docs: nothing from the internet
    app.state.services = services
    app.state.settings_provider = settings_provider
    if settings_store is not None and hasattr(services, "boundary"):
        # UI M3: allowed folders apply at once, also when config.toml is edited by hand.
        settings_store.on_change(lambda new: services.boundary.replace(new.workspaces))
    app.state.api_token = api_token
    app.state.settings_store = settings_store
    limiter = RateLimiter(lambda: settings_provider().rate_limit_per_minute)

    errors.install(app)
    app.include_router(build_router(1), prefix="/api/v1", include_in_schema=False)
    app.include_router(build_router(2), prefix="/api/v2")
    app.include_router(build_background_router(), prefix="/api/v2")      # M4: v2 only
    app.include_router(build_llm_router(), prefix="/api/v2")             # M5: v2 only
    app.include_router(build_knowledge_router(), prefix="/api/v2")       # M6: v2 only
    app.include_router(build_workflow_router(), prefix="/api/v2")        # M7: v2 only
    app.include_router(build_system_router(), prefix="/api/v2")          # UI M1: status, settings
    app.include_router(build_trust_router(), prefix="/api/v2")           # UI M8: rules, approvals, audit
    install_websocket(app)
    app.add_middleware(BodySizeLimit, limit_bytes=lambda: settings_provider().max_request_kb * 1024)

    @app.get("/health", tags=["meta"], summary="Is the service up? (no token needed, no data)")
    def health():
        return {"status": "ok"}

    @app.get("/api", tags=["meta"], summary="Which API versions exist (no token needed)")
    def api_versions():
        return {"versions": versions.describe(), "current": f"v{versions.CURRENT}"}

    @app.get("/docs", include_in_schema=False)
    def docs():
        return HTMLResponse(DOCS_HTML, headers={"Content-Security-Policy": DOCS_CSP})

    @app.middleware("http")
    async def observe(request: Request, call_next):
        request_id = uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        started = time.perf_counter()
        path = request.url.path
        api_version = versions.version_of(path)
        client = request.client.host if request.client else "unknown"
        try:
            if not host_is_local(request.headers.get("host")):
                response = errors.error_response(request, 400, "invalid_host",
                                                 "this service only answers requests addressed to this computer")
            elif api_version and versions.is_past_sunset(api_version, datetime.now(UTC).date()):
                response = errors.error_response(
                    request, 410, "version_retired",
                    f"/api/v{api_version} was retired; use /api/v{versions.CURRENT}")
            else:
                try:
                    if path.startswith("/api/"):
                        raise_if_rate_limited(limiter, client)
                    response = await call_next(request)
                except errors.ApiError as exc:
                    response = errors.error_response(request, exc.status, exc.code, exc.message, exc.details,
                                                     exc.headers)
        except Exception:
            logger.exception("unexpected error in %s %s (request %s)", request.method, path, request_id)
            response = JSONResponse(errors.error_body("internal_error", "internal error; see the log",
                                                      request_id), status_code=500)
        duration_ms = (time.perf_counter() - started) * 1000
        route = getattr(request.scope.get("route"), "path", None) or "unmatched"
        if api_version and not route.startswith("/api"):
            route = f"/api/v{api_version}{route}"
        observability.record(
            "http.request", "ok" if response.status_code < 500 else "error", duration_ms,
            method=request.method, route=route, status_code=response.status_code,
            request_id=request_id, api_version=f"v{api_version}" if api_version else None, client=client,
        )
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Content-Type-Options"] = "nosniff"
        if api_version:
            response.headers.update(versions.deprecation_headers(api_version, path))
        return response

    # UI M1: the Lumi frontend runs on its own address while being developed (http://127.0.0.1:5173), so
    # the browser asks first (CORS). Only pages on this computer listed in cors_origins get an answer.
    # Added last = outermost, so even refusals (401, 429) carry the headers and the page can read why.
    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings_provider().cors_origins), allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "If-Match", "Idempotency-Key", "Last-Event-ID",
                       "Content-Range", "X-Request-ID"],
        expose_headers=["ETag", "X-Request-ID", "Retry-After", "Deprecation", "Sunset", "Link", "Location"],
        max_age=600)
    return app
