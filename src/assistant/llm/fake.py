"""Scripted chat models: they answer from a script, so tests and demos never call a real model.

    script = Script()
    script.add("claude-opus-5-5", Fail("rate_limit"), "Done - moved to 3 pm.")
    script.add("claude-opus-5-5", ToolCall("move_event", {"event": "standup", "start": "..."}))

Steps, used in order for each model id:
    "text"            an answer
    ToolCall(...)     the model asks for one or more tools
    Fail(kind)        a failure of that kind (timeout, rate_limit, credit, ...)
    Odd()             an answer we cannot use (empty)
    a function        called with the messages; returns any of the above
When a model's steps run out it answers script.default (a function of the messages) or "OK.".
Token counts are worked out from the text (4 characters ~ 1 token) unless a step gives them.
"""

import itertools
import json
import threading
from collections import defaultdict, deque

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from pydantic import ConfigDict, Field

from assistant.llm.gateway import message_text

_ids = itertools.count(1)


class Fail(Exception):
    def __init__(self, kind: str, message: str = "", retry_after: float | None = None):
        super().__init__(message or f"scripted {kind}")
        self.kind = kind
        self.retry_after = retry_after


class Odd:
    """An answer that is not usable: no text and no tool call."""


class ToolCall:
    def __init__(self, name: str, args: dict, *more: tuple[str, dict], text: str = ""):
        self.calls = [(name, args), *more]
        self.text = text


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


class Script:
    def __init__(self, default=None):
        self.steps: dict[str, deque] = defaultdict(deque)
        self.calls: list[dict] = []              # every call: model, messages, tools
        self.default = default
        self._lock = threading.Lock()

    def add(self, model_id: str, *steps) -> "Script":
        self.steps[model_id].extend(steps)
        return self

    def next_step(self, model_id: str, messages, tools):
        with self._lock:
            self.calls.append({"model": model_id, "messages": list(messages), "tools": list(tools or [])})
            step = self.steps[model_id].popleft() if self.steps[model_id] else None
        if step is None:
            step = self.default(messages) if self.default else "OK."
        if callable(step) and not isinstance(step, (Fail, Odd, ToolCall)):
            step = step(messages)
        return step

    def calls_to(self, model_id: str) -> int:
        return sum(1 for c in self.calls if c["model"] == model_id)

    def model_factory(self):
        return lambda model_id: ScriptedChatModel(script=self, model_id=model_id)


class ScriptedChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    script: Script = Field(exclude=True)
    model_id: str
    tools: list = Field(default_factory=list, exclude=True)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"tools": list(tools)})

    def _message(self, messages) -> AIMessage:
        step = self.script.next_step(self.model_id, messages, self.tools)
        if isinstance(step, Fail):
            raise step
        input_tokens = sum(_tokens(message_text(m)) for m in messages) + 50 * len(self.tools)
        if isinstance(step, Odd):
            return AIMessage(content="", usage_metadata={"input_tokens": input_tokens, "output_tokens": 1,
                                                         "total_tokens": input_tokens + 1})
        if isinstance(step, AIMessage):
            return step
        if isinstance(step, ToolCall):
            calls = [{"name": n, "args": a, "id": f"call_{next(_ids)}", "type": "tool_call"} for n, a in step.calls]
            output = _tokens(step.text) + 20 * len(calls)
            return AIMessage(content=step.text, tool_calls=calls, response_metadata={"stop_reason": "tool_use"},
                             usage_metadata={"input_tokens": input_tokens, "output_tokens": output,
                                             "total_tokens": input_tokens + output})
        text = str(step)
        return AIMessage(content=text, response_metadata={"stop_reason": "end_turn"},
                         usage_metadata={"input_tokens": input_tokens, "output_tokens": _tokens(text),
                                         "total_tokens": input_tokens + _tokens(text)})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._message(messages))])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        message = self._message(messages)
        words = message_text(message).split(" ")
        for index, word in enumerate(words):
            if word or index == 0:
                text = word + (" " if index < len(words) - 1 else "")
                yield ChatGenerationChunk(message=AIMessageChunk(content=text))
        yield ChatGenerationChunk(message=AIMessageChunk(
            content="", usage_metadata=message.usage_metadata, response_metadata=message.response_metadata,
            tool_call_chunks=[{"name": c["name"], "args": json.dumps(c["args"]), "id": c["id"],
                               "index": i, "type": "tool_call_chunk"} for i, c in enumerate(message.tool_calls)]))


# Two scripted providers with three models, priced like real ones, for tests and the demo.
FAKE_MODELS = [
    # id, provider, tier, input, output, cache read, cache write (US$ per million tokens)
    ("fake-big", "fakeco", 4, "4", "20", "0.20", "5"),
    ("fake-mid", "fakeco", 3, "2", "10", "0.10", "2.50"),
    ("fake-small", "otherco", 2, "0.10", "0.50", "0.01", "0.125"),
]
FAKE_FALLBACK_ORDER = ["fake-mid", "fake-small"]


def install(services, script: Script, default: str = "fake-big") -> None:
    """Add the scripted providers and models to the catalog and make `default` the default model.
    Use with the setting llm_fallback_order = FAKE_FALLBACK_ORDER."""
    llm = services.store.llm
    for provider in ("fakeco", "otherco"):
        if llm.provider(provider) is None:
            llm.add_provider({"name": provider, "kind": "fake", "enabled": True})
        services.llm_registry.register_fake(provider, script.model_factory())
    for model_id, provider, tier, price_in, price_out, cache_read, cache_write in FAKE_MODELS:
        if llm.model(model_id) is None:
            llm.add_model({"id": model_id, "provider": provider, "display_name": model_id, "tier": tier,
                           "input_price": price_in, "output_price": price_out, "cache_read_price": cache_read,
                           "cache_write_price": cache_write, "context_window": 200_000, "enabled": True})
    llm.set_state("default_model", default)
