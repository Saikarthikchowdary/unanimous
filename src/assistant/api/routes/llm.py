"""M5 routes, under /api/v2 only.

    models     GET /llm/providers, POST /llm/providers, PATCH /llm/providers/{name}
               GET /llm/models, GET/PATCH /llm/models/{id}, POST /llm/models
               GET /llm/default-model, PUT /llm/default-model {model, confirm}
               GET /llm/check?model=...  (what switching would mean, without switching)
               GET /llm/settings         (retries, waits, fallback order... - change them in config.toml)
    usage      GET /llm/usage?group_by=model|provider|assistant|purpose|day|prompt_version|status
               GET /llm/usage/explain    (the costliest turns, and why)
               GET /llm/requests, GET /llm/requests/{id} (input, output, every try, which model and why)
    assistants GET /assistants, PUT /assistants/{name}/model
               POST /assistants/{name}/chat, POST /assistants/{name}/chat/stream (Server-Sent Events)
               GET /assistants/prompts   (each wording, with its thumbs up/down and cost per turn)
    reading    GET /conversations, GET /conversations/{id}   (no model involved: works offline)
               POST /messages/{id}/feedback
    memory     GET /memories, POST /memories, DELETE /memories/{id}

No answer ever contains an API key: providers show only the NAME of the variable and key_present.
"""

from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from assistant.api import streams
from assistant.api.http import etag, idempotent, json_response, parse_if_match
from assistant.api.routes.records import IDEMPOTENCY_KEY
from assistant.api.security import require_token
from assistant.llm import usage as usage_report
from assistant.services.errors import InvalidInput, NotFound
from assistant.services.records import storage_errors
from assistant.storage import DataValidationError, NotFoundError

SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
LLM_SETTINGS = ("llm_max_retries", "llm_retry_wait_seconds", "llm_retry_max_wait_seconds", "llm_timeout_seconds",
                "llm_retry_on", "llm_fallback_on", "llm_fallback_order", "llm_max_output_tokens", "llm_effort",
                "llm_max_concurrent", "llm_context_tokens", "llm_summary_model", "llm_warn_price_ratio")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProviderCreate(Strict):
    name: str = Field(description="as LangChain names it, e.g. openai, google_genai, mistralai")
    kind: Literal["anthropic", "langchain", "fake"] = "langchain"
    package: str | None = Field(default=None, description="python package it needs, e.g. langchain_openai")
    key_env: str | None = Field(default=None, description="NAME of the variable in .env, e.g. OPENAI_API_KEY")
    enabled: bool = True


class ProviderChange(Strict):
    package: str | None = None
    key_env: str | None = None
    enabled: bool | None = None


class LongContext(Strict):
    above_tokens: int
    input: str | float | None = None
    output: str | float | None = None
    cache_read: str | float | None = None
    cache_write: str | float | None = None


class ModelCreate(Strict):
    id: str = Field(description="the provider's name for the model")
    provider: str
    display_name: str | None = None
    tier: int = Field(description="1 (smallest) to 5 (strongest)")
    input_price: str | float = Field(description="US dollars per million input tokens")
    output_price: str | float
    cache_read_price: str | float | None = None
    cache_write_price: str | float | None = None
    long_context: LongContext | None = None
    context_window: int | None = None
    enabled: bool = True
    price_checked_on: str | None = None
    notes: str = ""


class ModelChange(Strict):
    display_name: str | None = None
    tier: int | None = None
    input_price: str | float | None = None
    output_price: str | float | None = None
    cache_read_price: str | float | None = None
    cache_write_price: str | float | None = None
    long_context: LongContext | None = None
    context_window: int | None = None
    enabled: bool | None = None
    price_checked_on: str | None = None
    notes: str | None = None


class ModelChoice(Strict):
    model: str | None = Field(description="a model id; null (assistants only) = use the default model")
    confirm: bool = Field(default=False, description="go ahead although the model is stronger or dearer")


class ChatRequest(Strict):
    message: str = Field(min_length=1, max_length=20_000)
    conversation_id: str | None = None
    model: str | None = Field(default=None, description="use this model for this message only")
    confirm_model: bool = False


class FeedbackRequest(Strict):
    rating: Literal["up", "down"]
    comment: str = Field(default="", max_length=2000)


class MemoryCreate(Strict):
    content: str = Field(min_length=1, max_length=2000)
    category: str = "fact"
    pinned: bool = False
    subject: str = Field(default="", max_length=100, description="M7: what it is about, e.g. 'home city'")
    valid_until: date | None = Field(default=None, description="M7: after this day it is no longer used")


def services(request: Request):
    return request.app.state.services


def _dump(values: BaseModel) -> dict:
    data = values.model_dump(exclude_unset=True)
    if isinstance(data.get("long_context"), dict):
        data["long_context"] = {k: v for k, v in data["long_context"].items() if v is not None}
    return {k: v for k, v in data.items() if v is not None or k == "long_context"}


def _period(request: Request, since: date | None, until: date | None) -> tuple:
    """Whole days in the user's time zone: since <= day < until+1."""
    zone = ZoneInfo(request.app.state.settings_provider().timezone)
    start = datetime.combine(since, time(0), zone) if since else None
    end = datetime.combine(until + timedelta(days=1), time(0), zone) if until else None
    return start, end, zone


def build_llm_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_token)])

    # ---------------- providers and models ----------------
    @router.get("/llm/providers", tags=["llm"], summary="Providers, whether each can be used now, and their models")
    def list_providers(request: Request):
        return json_response(200, services(request).catalog.providers())

    @router.post("/llm/providers", status_code=201, tags=["llm"],
                 summary="Add a provider (install its LangChain package and put its key in .env first)")
    def add_provider(request: Request, body: ProviderCreate):
        return json_response(201, services(request).catalog.add_provider(_dump(body)))

    @router.patch("/llm/providers/{name}", tags=["llm"],
                  summary="Switch a provider on or off, or change its key's variable")
    def change_provider(request: Request, name: str, body: ProviderChange):
        return json_response(200, services(request).catalog.update_provider(name, _dump(body)))

    @router.get("/llm/models", tags=["llm"], summary="Every model with its price (US$ per million tokens)")
    def list_models(request: Request, provider: str | None = None):
        return json_response(200, services(request).catalog.models(provider))

    @router.get("/llm/models/{model_id:path}", tags=["llm"], summary="One model")
    def get_model(request: Request, model_id: str):
        catalog = services(request).catalog
        return json_response(200, catalog.describe_model(catalog.model(model_id)))

    @router.post("/llm/models", status_code=201, tags=["llm"], summary="Add a model and its prices")
    def add_model(request: Request, body: ModelCreate):
        return json_response(201, services(request).catalog.add_model(_dump(body)))

    @router.patch("/llm/models/{model_id:path}", tags=["llm"],
                  summary="Change a model's prices, tier, or switch it off (not while it is in use)")
    def change_model(request: Request, model_id: str, body: ModelChange):
        return json_response(200, services(request).catalog.update_model(model_id, _dump(body)))

    # ---------------- which model ----------------
    @router.get("/llm/default-model", tags=["llm"], summary="The model every request uses unless told otherwise")
    def default_model(request: Request):
        catalog = services(request).catalog
        model_id = catalog.default_model()
        model = catalog.llm.model(model_id)
        return json_response(200, {"model": model_id, "details": catalog.describe_model(model) if model else None,
                                   "fallback_order": catalog.fallback_order(model_id),
                                   "assistant_models": catalog.assistant_models()})

    @router.put("/llm/default-model", tags=["llm"],
                summary="Change the default model: refused if unavailable; 409 asks to confirm a stronger or "
                        "dearer one (send confirm=true)")
    def set_default_model(request: Request, body: ModelChoice):
        if not body.model:
            raise InvalidInput("model: name the new default model")
        return json_response(200, services(request).catalog.set_default(body.model, body.confirm))

    @router.get("/llm/check", tags=["llm"], summary="What switching to a model would mean (changes nothing)")
    def check_model(request: Request, model: str, assistant: str | None = None):
        catalog = services(request).catalog
        current = catalog.model_for(assistant)[0] if assistant else catalog.default_model()
        return json_response(200, catalog.check_switch(current, model))

    @router.get("/llm/settings", tags=["llm"],
                summary="Retry, wait, fallback and limit settings in use (change them in config.toml; live)")
    def llm_settings(request: Request):
        current = request.app.state.settings_provider()
        return json_response(200, {name: getattr(current, name) for name in LLM_SETTINGS})

    # ---------------- usage ----------------
    @router.get("/llm/usage", tags=["usage"], summary="Total cost and tokens, grouped (failed tries included)")
    def get_usage(request: Request, since: date | None = None, until: date | None = None,
                  group_by: str = Query(default="model", description="model, provider, assistant, purpose, day, "
                                                                       "prompt_version or status")):
        start, end, zone = _period(request, since, until)
        try:
            report = services(request).store.llm.usage(start, end, group_by, zone)
        except DataValidationError as exc:
            raise InvalidInput(str(exc)) from None
        return json_response(200, {"since": since, "until": until, **report})

    @router.get("/llm/usage/explain", tags=["usage"], summary="The costliest turns, and why they cost so much")
    def explain_usage(request: Request, since: date | None = None, until: date | None = None,
                      limit: int = Query(default=10, ge=1, le=100)):
        start, end, _ = _period(request, since, until)
        svc = services(request)
        return json_response(200, usage_report.explain(svc.store, start, end, limit,
                                                       usable=lambda m: svc.catalog.problem(m)[0] is None))

    @router.get("/llm/requests", tags=["usage"], summary="Model requests, newest first")
    def list_requests(request: Request, conversation_id: str | None = None, assistant: str | None = None,
                      status: str | None = None, limit: int = Query(default=50, ge=1, le=500),
                      offset: int = Query(default=0, ge=0)):
        items = services(request).store.llm.list_requests(conversation_id=conversation_id, assistant=assistant,
                                                          status=status, limit=limit, offset=offset)
        return json_response(200, items)

    @router.get("/llm/requests/{request_id}", tags=["usage"],
                summary="One request: input, output, every try (model, why, error, tokens, cost)")
    def get_request(request: Request, request_id: str):
        try:
            return json_response(200, services(request).store.llm.request(request_id))
        except NotFoundError:
            raise NotFound(f"no request {request_id!r}") from None

    # ---------------- assistants ----------------
    @router.get("/assistants", tags=["assistants"], summary="The assistants, their model and prompt version")
    def list_assistants(request: Request):
        return json_response(200, services(request).assistants.describe())

    @router.put("/assistants/{name}/model", tags=["assistants"],
                summary="Give one assistant its own model (null: back to the default); same checks as the default")
    def set_assistant_model(request: Request, name: str, body: ModelChoice):
        svc = services(request)
        svc.assistants.spec(name)
        return json_response(200, svc.catalog.set_assistant_model(name, body.model, body.confirm))

    @router.post("/assistants/{name}/chat", tags=["assistants"],
                 summary="Send a message; the reply says which model answered, why, what it changed and the cost")
    def chat(request: Request, name: str, body: ChatRequest, idempotency_key: str | None = IDEMPOTENCY_KEY):
        def action():
            result = services(request).assistants.chat(name, body.message, body.conversation_id, model=body.model,
                                                        confirm_model=body.confirm_model)
            return 200, result, None
        return idempotent(request, body.model_dump(), action)

    @router.post("/assistants/{name}/chat/stream", tags=["assistants"], response_class=StreamingResponse,
                 summary="The same, with the answer sent as it is written (Server-Sent Events: chunk ... done)")
    async def chat_stream(request: Request, name: str, body: ChatRequest):
        services(request).assistants.spec(name)
        params = {"assistant": name, **body.model_dump()}
        events = streams.answer_events(request, services(request), "chat", params)
        return StreamingResponse(events, media_type="text/event-stream", headers=SSE_HEADERS)

    @router.get("/assistants/prompts", tags=["assistants"],
                summary="Every prompt wording used, with replies, thumbs up/down, failures and cost per turn")
    def prompt_versions(request: Request, assistant: str | None = None, include_text: bool = False):
        store = services(request).store
        stats = {(s["assistant"], s["prompt_version"]): s for s in store.llm.prompt_stats(assistant)}
        rows = []
        for version in store.llm.prompt_versions(assistant):
            row = {"assistant": version["assistant"], "prompt_version": version["version"],
                   "first_used_at": version["first_used_at"],
                   **{k: v for k, v in stats.get((version["assistant"], version["version"]), {}).items()
                      if k not in ("assistant", "prompt_version")}}
            if include_text:
                row["text"] = version["text"]
            rows.append(row)
        return json_response(200, rows)

    # ---------------- reading conversations (offline) ----------------
    @router.get("/conversations", tags=["conversations"], summary="Conversations, most recently changed first")
    def list_conversations(request: Request, limit: int = Query(default=50, ge=1, le=500),
                           offset: int = Query(default=0, ge=0)):
        with storage_errors():
            items = services(request).store.conversations.list_items(limit=limit, offset=offset)
        items.sort(key=lambda c: c["last_activity_at"], reverse=True)
        return json_response(200, items)

    @router.get("/conversations/{conversation_id}", tags=["conversations"],
                summary="A whole conversation: messages, what each reply changed, model, cost, your ratings")
    def get_conversation(request: Request, conversation_id: str):
        return json_response(200, services(request).assistants.conversation(conversation_id))

    @router.post("/messages/{message_id}/feedback", tags=["conversations"],
                 summary="Rate an assistant reply (thumbs up or down, and why)")
    def feedback(request: Request, message_id: str, body: FeedbackRequest):
        try:
            saved = services(request).store.llm.set_feedback(message_id, body.rating, body.comment)
        except NotFoundError:
            raise NotFound(f"no message {message_id!r}") from None
        except DataValidationError as exc:
            raise InvalidInput(str(exc)) from None
        return json_response(200, saved)

    # ---------------- memories ----------------
    @router.get("/memories", tags=["memory"],
                summary="What the assistants remember about you (with source, confidence and status)")
    def list_memories(request: Request, category: str | None = None, status: str | None = None,
                      usable: bool = Query(default=False, description="only what the assistants are given now")):
        memories = services(request).memories
        items = memories.usable() if usable else memories.known(status)
        return json_response(200, [m for m in items if category is None or m["category"] == category])

    @router.post("/memories", status_code=201, tags=["memory"],
                 summary="Tell the assistants something to remember (category: fact, preference, "
                         "scheduling_rule, style:<assistant>)")
    def add_memory(request: Request, body: MemoryCreate):
        values = body.model_dump()
        if values["valid_until"] is not None:
            values["valid_until"] = datetime.combine(values["valid_until"], time(23, 59), tzinfo=ZoneInfo("UTC"))
        memory = services(request).memories.add_by_user(values)
        return json_response(201, memory, {"ETag": etag(memory["version"])})

    @router.delete("/memories/{memory_id}", tags=["memory"],
                   summary="Forget: to the trash, or with forever=true gone for good (history too) and never "
                           "learned again")
    def delete_memory(request: Request, memory_id: str, if_match: str | None = Header(default=None),
                      forever: bool = False):
        memories = services(request).memories
        if forever:
            return json_response(200, memories.forget(memory_id, parse_if_match(if_match), forever=True))
        return json_response(200, memories.delete(memory_id, parse_if_match(if_match)))

    return router
