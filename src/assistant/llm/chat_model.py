"""GatewayChatModel: a LangChain chat model whose every call goes through the gateway.

LangChain and LangGraph agents (create_agent) only know "a chat model". Giving them this one means
the agent's every step - including each round of tool calling - is a gateway request: retried,
fallen back, recorded and priced like any other. One is made per conversation turn, carrying who
is asking (assistant, conversation, turn, prompt version) so the records can be grouped later.
"""

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict, Field


class GatewayChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    gateway: Any = Field(exclude=True)
    model: str | None = None                 # None: the assistant's model or the default
    model_reason: str | None = None
    purpose: str = "chat"
    assistant: str | None = None
    conversation_id: str | None = None
    turn_id: str | None = None
    prompt_version: str | None = None
    tools: list = Field(default_factory=list, exclude=True)
    on_chunk: Any = Field(default=None, exclude=True)        # streamed text goes here
    cancel: Any = Field(default=None, exclude=True)          # threading.Event: the user pressed stop
    explanation: dict | None = None
    results: list = Field(default_factory=list, exclude=True)   # every CallResult of this turn

    @property
    def _llm_type(self) -> str:
        return "assistant-gateway"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        # Keep the tools; the gateway binds them to whichever real model it ends up calling.
        return self.model_copy(update={"tools": list(tools)})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        result = self.gateway.invoke(
            messages, tools=self.tools, model=self.model, model_reason=self.model_reason, purpose=self.purpose,
            assistant=self.assistant, conversation_id=self.conversation_id, turn_id=self.turn_id,
            prompt_version=self.prompt_version, on_chunk=self.on_chunk, cancel=self.cancel,
            explanation=self.explanation)
        self.results.append(result)
        return ChatResult(generations=[ChatGeneration(message=result.message)])
