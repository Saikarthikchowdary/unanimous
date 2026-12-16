"""The gateway: the ONE place a model is called from. Everything else (assistants, summaries, the
chat stream) asks the gateway, never a provider directly.

For every request it:
1. waits for a free slot (at most `llm_max_concurrent` model calls at once - the work limiter);
2. tries the first model (the one asked for, the assistant's, or the default - and says which/why);
3. on a failure it classifies it (errors.classify) and, following the user's settings,
     retries the SAME model (llm_retry_on, llm_max_retries, waits llm_retry_wait_seconds x 2^n,
     never longer than llm_retry_max_wait_seconds; a provider's Retry-After is respected, but if it
     asks for longer than that maximum we move on instead of making the user wait),
     or falls back to the next model in llm_fallback_order (llm_fallback_on),
     or stops at once (anything else, e.g. an invalid request);
   a provider-wide failure (no key, no credit, key refused) skips that provider's other models;
4. records the request and EVERY try (failed, skipped and successful) with tokens and cost;
5. raises AllModelsFailed - saying what was tried - when nothing is left.
"""

import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal

from langchain_core.messages import AIMessage, BaseMessage, message_chunk_to_message

from assistant import observability
from assistant.llm import pricing
from assistant.llm.errors import (
    PROVIDER_WIDE, AllModelsFailed, BadResponse, Refusal, RequestRejected, StoppedByUser, StreamCut, classify,
    describe, explain_exhausted, retry_after_seconds,
)
from assistant.redact import redact
from assistant.storage.llm import money

SKIP_KINDS = {"unknown": "unknown_model", "disabled": "disabled", "provider_disabled": "disabled",
              "not_installed": "not_installed", "no_key": "no_key"}


class Cancelled(Exception):
    kind = "cancelled"


@dataclass
class CallResult:
    message: AIMessage
    request_id: str
    model: str
    provider: str
    cost_usd: str
    tries: list = field(default_factory=list)

    @property
    def fallback_used(self) -> bool:
        return any(t["model"] != self.model for t in self.tries)


class Limiter:
    """At most limit() callers inside at once; the limit is read each time (a live setting)."""

    def __init__(self, limit):
        self._limit = limit
        self._cond = threading.Condition()
        self.active = 0

    @contextmanager
    def slot(self, cancel: threading.Event | None = None):
        with self._cond:
            while self.active >= self._limit():
                if cancel is not None and cancel.is_set():
                    raise Cancelled("stopped while waiting for a free slot")
                self._cond.wait(0.2)
            self.active += 1
        try:
            yield
        finally:
            with self._cond:
                self.active -= 1
                self._cond.notify_all()


def message_text(message) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "".join(parts)


def serialize_messages(messages: list[BaseMessage]) -> list[dict]:
    """What is kept of the input: role, text, tool calls - with anything secret-looking masked."""
    shown = []
    for message in messages:
        item = {"role": message.type, "content": redact(message_text(message))}
        if getattr(message, "tool_calls", None):
            item["tool_calls"] = redact([{"name": c["name"], "args": c["args"]} for c in message.tool_calls])
        if getattr(message, "name", None):
            item["name"] = message.name
        shown.append(item)
    return shown


def _tool_names(tools) -> list[str]:
    names = []
    for tool in tools or []:
        name = getattr(tool, "name", None) or (tool.get("name") if isinstance(tool, dict) else None)
        names.append(name or getattr(tool, "__name__", "tool"))
    return names


def check_response(message: AIMessage, tool_names: list[str]) -> None:
    """Something odd came back? (empty, a refusal, a broken or unknown tool call)"""
    stop = (message.response_metadata or {}).get("stop_reason") or (message.response_metadata or {}).get(
        "finish_reason")
    if stop == "refusal":
        raise Refusal("the model declined to answer")
    if getattr(message, "invalid_tool_calls", None):
        raise BadResponse(f"broken tool call: {message.invalid_tool_calls[0].get('error') or 'unreadable arguments'}")
    for call in message.tool_calls or []:
        if call["name"] not in tool_names:
            raise BadResponse(f"asked for a tool that does not exist: {call['name']!r}")
    if not message_text(message).strip() and not message.tool_calls:
        raise BadResponse("empty answer")


class Gateway:
    def __init__(self, store, catalog, registry, settings_provider, *, sleep=time.sleep):
        self.llm = store.llm
        self.catalog = catalog
        self.registry = registry
        self.settings = settings_provider
        self.sleep = sleep                                   # tests pass a fake: no real waiting
        self.limiter = Limiter(lambda: self.settings().llm_max_concurrent)

    # ---------------- one model call ----------------

    def _call(self, chat, messages, on_chunk, cancel) -> tuple[AIMessage, bool]:
        """Returns (message, text_was_shown). Streams pieces to on_chunk when given."""
        if on_chunk is None:
            return chat.invoke(messages), False
        full, shown = None, False
        try:
            for chunk in chat.stream(messages):
                if cancel is not None and cancel.is_set():
                    raise Cancelled("stopped by the user")
                full = chunk if full is None else full + chunk
                text = message_text(chunk)
                if text:
                    on_chunk(text)
                    shown = True
        except Cancelled:
            raise
        except Exception as exc:
            if shown:                                        # the user already saw part of it
                raise StreamCut(f"the answer broke off ({classify(exc)}): {describe(exc)}") from exc
            raise
        if full is None:
            raise BadResponse("empty answer")
        return message_chunk_to_message(full), shown

    def _wait(self, retry: int, exc, settings) -> float | None:
        """Seconds to wait before retry number retry+1; None = do not retry (asked to wait too long)."""
        wait = min(settings.llm_retry_wait_seconds * (2 ** retry), settings.llm_retry_max_wait_seconds)
        asked = retry_after_seconds(exc)
        if asked is not None:
            if asked > settings.llm_retry_max_wait_seconds:
                return None
            wait = max(wait, asked)
        return wait

    # ---------------- the request ----------------

    def invoke(self, messages: list[BaseMessage], *, tools=None, model: str | None = None,
               model_reason: str | None = None, purpose: str = "chat", assistant: str | None = None,
               conversation_id: str | None = None, turn_id: str | None = None,
               prompt_version: str | None = None, on_chunk=None, cancel: threading.Event | None = None,
               explanation: dict | None = None) -> CallResult:
        settings = self.settings()
        self.catalog.register_keys()
        if model is None:
            model, model_reason = self.catalog.model_for(assistant)
        elif model_reason is None:
            model_reason = "asked for in this request"
        chain = [model, *self.catalog.fallback_order(model)]
        tool_names = _tool_names(tools)
        request_id = self.llm.start_request({
            "purpose": purpose, "assistant": assistant, "conversation_id": conversation_id, "turn_id": turn_id,
            "prompt_version": prompt_version, "requested_model": model, "model_reason": model_reason or "",
            "input": {"messages": serialize_messages(messages), "tools": tool_names},
            "explanation": explanation,
        })
        started = time.perf_counter()
        tried: list[dict] = []
        failed_providers: dict[str, str] = {}

        def note(values: dict) -> dict:
            key_env = values.pop("_key_env", None)
            attempt = self.llm.add_attempt(request_id, values)
            tried.append({k: attempt[k] for k in ("n", "model", "provider", "status", "error_kind", "error",
                                                  "reason", "cost_usd")} | {"key_env": key_env})
            observability.record(
                "llm.attempt", "ok" if attempt["status"] == "ok" else "error", attempt["duration_ms"],
                cost_usd=float(Decimal(attempt["cost_usd"])) if attempt["status"] != "skipped" else None,
                request_id=request_id, n=attempt["n"], model=attempt["model"], provider=attempt["provider"],
                attempt_status=attempt["status"], error_kind=attempt["error_kind"], purpose=purpose,
                assistant=assistant, input_tokens=attempt["input_tokens"], output_tokens=attempt["output_tokens"])
            return attempt

        def fail(error_class, message: str, kind: str):
            self.llm.finish_request(request_id, {"status": "failed", "error_kind": kind, "error": message,
                                                 "duration_ms": (time.perf_counter() - started) * 1000})
            observability.record("llm.request", "error", (time.perf_counter() - started) * 1000,
                                 request_id=request_id, purpose=purpose, error_kind=kind, tries=len(tried))
            return error_class(message, [{k: v for k, v in t.items() if k != "key_env"} for t in tried],
                               request_id)

        why = model_reason or "the default model"
        try:
            with self.limiter.slot(cancel):
                for model_id in chain:
                    model_row = self.llm.model(model_id)
                    provider_name = model_row["provider"] if model_row else None
                    provider = self.llm.provider(provider_name) if provider_name else None
                    if provider_name in failed_providers:
                        note({"model": model_id, "provider": provider_name, "status": "skipped", "reason": why,
                              "error_kind": failed_providers[provider_name], "duration_ms": 0,
                              "error": f"skipped: {provider_name} already failed with "
                                       f"{failed_providers[provider_name]}", "_key_env": provider.get("key_env")})
                        why = f"fallback after {failed_providers[provider_name]} on {provider_name}"
                        continue
                    problem, text = self.catalog.problem(model_id)
                    if problem is not None:
                        note({"model": model_id, "provider": provider_name, "status": "skipped", "reason": why,
                              "error_kind": SKIP_KINDS.get(problem, problem), "error": f"skipped: {text}",
                              "duration_ms": 0, "_key_env": (provider or {}).get("key_env")})
                        if problem == "no_key" and provider_name:
                            failed_providers[provider_name] = "no_key"
                        why = f"fallback: {model_id} could not be used ({problem})"
                        continue

                    waited = None
                    for retry in range(settings.llm_max_retries + 1):
                        if cancel is not None and cancel.is_set():
                            raise Cancelled("stopped by the user")
                        attempt_started = time.perf_counter()
                        message, tokens, shown = None, None, False
                        try:
                            chat = self.registry.build(provider, model_row, settings, streaming=on_chunk is not None)
                            if tools:
                                chat = chat.bind_tools(tools)
                            message, shown = self._call(chat, messages, on_chunk, cancel)
                            tokens = pricing.usage_numbers(message.usage_metadata)
                            check_response(message, tool_names)
                        except Cancelled:
                            raise
                        except Exception as exc:                          # noqa: BLE001 - classified below
                            kind = classify(exc)
                            tokens = tokens or {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
                                                "cache_write_tokens": 0}
                            prices = pricing.prices_for(model_row, tokens["input_tokens"])
                            spent = pricing.cost(prices, tokens)              # an odd answer still costs money
                            note({"model": model_id, "provider": provider_name, "status": "failed",
                                  "reason": why, "error_kind": kind, "error": describe(exc), **tokens,
                                  "cost_usd": money(spent), "prices": prices, "waited_ms": waited,
                                  "duration_ms": (time.perf_counter() - attempt_started) * 1000,
                                  "_key_env": provider.get("key_env")})
                            if kind == "stream_cut":
                                raise fail(RequestRejected, str(exc), kind) from None
                            if kind in settings.llm_retry_on and retry < settings.llm_max_retries:
                                wait = self._wait(retry, exc, settings)
                                if wait is not None:
                                    why = f"retry {retry + 1} after {kind}"
                                    waited = wait * 1000
                                    self.sleep(wait)
                                    continue
                            if kind not in settings.llm_fallback_on:
                                raise fail(RequestRejected, f"{model_id} refused the request ({kind}): "
                                                            f"{describe(exc)}. Trying again would not help.",
                                           kind) from None
                            if kind in PROVIDER_WIDE:
                                failed_providers[provider_name] = kind
                            why = f"fallback after {kind} on {model_id}"
                            break
                        # ---- success ----
                        prices = pricing.prices_for(model_row, tokens["input_tokens"])
                        spent = pricing.cost(prices, tokens)
                        note({"model": model_id, "provider": provider_name, "status": "ok", "reason": why,
                              **tokens, "cost_usd": money(spent), "prices": prices, "waited_ms": waited,
                              "duration_ms": (time.perf_counter() - attempt_started) * 1000})
                        output = {"content": redact(message_text(message)),
                                  "tool_calls": redact([{"name": c["name"], "args": c["args"]}
                                                        for c in message.tool_calls or []]),
                                  "stop_reason": (message.response_metadata or {}).get("stop_reason")}
                        record = self.llm.finish_request(request_id, {
                            "status": "ok", "final_model": model_id, "final_provider": provider_name,
                            "output": output, "duration_ms": (time.perf_counter() - started) * 1000})
                        observability.record("llm.request", "ok", record["duration_ms"],
                                             cost_usd=float(Decimal(record["cost_usd"])), request_id=request_id,
                                             purpose=purpose, model=model_id, tries=len(tried),
                                             fallback=model_id != model)
                        return CallResult(message, request_id, model_id, provider_name, record["cost_usd"],
                                          [{k: v for k, v in t.items() if k != "key_env"} for t in tried])
        except Cancelled as exc:
            raise fail(StoppedByUser, str(exc), "cancelled") from None
        raise fail(AllModelsFailed, explain_exhausted(tried), "exhausted")
