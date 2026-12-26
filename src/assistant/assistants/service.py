"""Run one turn of a conversation with an assistant.

A turn:
 1. check the model (if the user asked for one: unavailable -> stop; stronger/dearer -> confirm);
 2. save the user's message first (so it is never lost, even if no model can answer);
 3. build what the model sees: the assistant's prompt, what the user asked to remember, scheduling
    rules, the summary of older turns, sentences that must not be lost, and the newest turns that fit;
 4. run a LangChain agent (create_agent, a LangGraph graph) whose model is the gateway;
 5. save the reply with what it changed, which model(s) answered and why, the cost and the prompt version.
History lives in our own database (not in the agent's memory), so after a restart, or offline, the
conversation is all there.
"""

import logging
import re
import threading
from dataclasses import dataclass
from datetime import UTC
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool

from assistant import observability
from assistant.assistants import context as ctxmod
from assistant.assistants.prompts import load_prompt
from assistant.assistants.knowledge_tools import document_tools, table_tools
from assistant.assistants.tools import ToolContext, calendar_tools, memory_tools, task_tools, undo_tool
from assistant.domain import new_id
from assistant.llm.chat_model import GatewayChatModel
from assistant.llm.errors import AllModelsFailed, GatewayError, StoppedByUser
from assistant.llm.gateway import message_text
from assistant.redact import redact_text
from assistant.services.errors import InvalidInput, LLMRequestRejected, LLMUnavailable, NotFound
from assistant.services.records import storage_errors
from assistant.storage.llm import money

MAX_MESSAGE_CHARS = 20_000
MAX_MODEL_CALLS_PER_TURN = 12          # tool-calling rounds; stops a looping agent from spending on


@dataclass(frozen=True)
class AssistantSpec:
    name: str
    description: str
    changes_data: bool


logger = logging.getLogger(__name__)

ASSISTANTS = {
    "general": AssistantSpec("general", "General chatbot: questions, writing, thinking things through.", False),
    "personal": AssistantSpec("personal", "Personal assistant: knows your preferences and what you asked it to "
                                          "remember; can look at (not change) your calendar and tasks.", False),
    "calendar": AssistantSpec("calendar", "Calendar assistant: finds, creates, moves and cancels events, "
                                          "following your scheduling rules.", True),
    "tasks": AssistantSpec("tasks", "Task assistant: finds, creates, changes, completes and deletes tasks.", True),
    # M6: answers from the user's documents, with sources, only within the folders each may reach
    "documents": AssistantSpec("documents", "Document assistant: answers questions from your documents, with "
                                            "sources; says so when they do not contain the answer.", False),
    "research": AssistantSpec("research", "Research assistant: compares and combines several documents, shows "
                                          "contradictions, and sources every claim.", False),
    "tables": AssistantSpec("tables", "Spreadsheet assistant: answers questions about CSV and Excel tables by "
                                      "calculating (read-only SQL), and points out blank rows and odd columns.", False),
}
_CITATION = re.compile(r"\[S(\d+)\]")


class AssistantService:
    def __init__(self, services, gateway, catalog, settings_provider, prompt_dir: Path | None = None):
        self.services = services
        self.store = services.store
        self.gateway = gateway
        self.catalog = catalog
        self.settings = settings_provider
        self.prompt_dir = prompt_dir

    # ---------------- describing ----------------

    def spec(self, name: str) -> AssistantSpec:
        if name not in ASSISTANTS:
            raise NotFound(f"no assistant {name!r}; there are: {', '.join(ASSISTANTS)}", kind="assistant", id=name)
        return ASSISTANTS[name]

    def prompt(self, name: str) -> tuple[str, str, str]:
        return load_prompt(name, self.prompt_dir)

    def describe(self) -> list[dict]:
        rows = []
        for name, spec in ASSISTANTS.items():
            text, version, source = self.prompt(name)
            model, reason = self.catalog.model_for(name)
            rows.append({"name": name, "description": spec.description, "changes_data": spec.changes_data,
                         "model": model, "model_reason": reason, "prompt_version": version, "prompt_source": source})
        return rows

    # ---------------- building the turn ----------------

    def _tools(self, name: str, ctx: ToolContext) -> list:
        tools = memory_tools(ctx)
        if name == "personal":
            tools += calendar_tools(ctx, read_only=True) + task_tools(ctx, read_only=True)
        elif name == "calendar":
            tools += calendar_tools(ctx) + [undo_tool(ctx)]
        elif name == "tasks":
            tools += task_tools(ctx) + [undo_tool(ctx)]
        elif name == "documents":
            tools += document_tools(ctx)
        elif name == "research":
            tools += document_tools(ctx, research=True)
        elif name == "tables":
            tools += table_tools(ctx) + document_tools(ctx)
        return self._guard(ctx, tools)

    def _guard(self, ctx: ToolContext, tools: list) -> list:
        """UI M8: every tool goes through here. Labels like [EMAIL_1] in the model's arguments become the
        real values again (the work is done on this computer), what the tool says back is hidden again
        before the model sees it, and writes and deletes are checked against the rules first."""
        trust = getattr(self.services, "trust", None)
        if trust is None:
            return tools
        from assistant.services.trust import TOOL_ACTIONS

        vault = trust.vault
        guarded = []
        for tool in tools:
            def run(_inner=tool.func, _name=tool.name, **kwargs):
                args = vault.unmask_value(ctx.conversation_id, kwargs)
                if _name in TOOL_ACTIONS:
                    out = trust.gate(ctx, _name, args, lambda: _inner(**args))
                else:
                    out = _inner(**args)
                return vault.mask(ctx.conversation_id, out) if isinstance(out, str) else out

            guarded.append(StructuredTool.from_function(func=run, name=tool.name, description=tool.description,
                                                        args_schema=tool.args_schema))
        return guarded

    def run_approved(self, approval: dict) -> str:
        """UI M8: the user approved an action an assistant asked for: do it now, as that assistant."""
        settings = self.settings()
        conversation_id = approval.get("conversation_id")
        conversations = self.store.conversations
        previous = []
        if conversation_id:
            previous = [a for m in conversations.messages(conversation_id) if m["role"] == "assistant"
                        for a in (m.get("data") or {}).get("actions") or []]
        ctx = ToolContext(self.services, approval["assistant"], settings.timezone,
                          self.services.clock.now().astimezone(UTC), conversation_id, previous,
                          user_text=approval.get("asked_by_user") or "")
        ctx.approved = True
        tool = next((t for t in self._tools(approval["assistant"], ctx) if t.name == approval["tool"]), None)
        if tool is None:
            raise InvalidInput(f"the {approval['assistant']} assistant has no tool {approval['tool']}")
        result = tool.func(**approval["args"])
        result = self.services.trust.vault.unmask(conversation_id, result)
        if conversation_id:
            conversations.add_message(conversation_id, "assistant", f"Approved by you: {result}",
                                      data={"assistant": approval["assistant"], "actions": ctx.actions,
                                            "approval_id": approval["id"]})
        return result

    def _about_user(self, name: str) -> str:
        # M7: only facts that are active, sure enough (memory_min_confidence) and not past their end date
        memories = self.services.memories.usable()
        sections = []
        preferences = [m["content"] for m in memories if m["category"] in ("preference", f"style:{name}")]
        if preferences:
            sections.append("The user's preferences (follow them):\n" + "\n".join(f"- {p}" for p in preferences))
        scheduling = [m["content"] for m in memories if m["category"] == "scheduling_rule"]
        if scheduling:
            sections.append("The user's scheduling rules (the calendar tools enforce them):\n"
                            + "\n".join(f"- {r}" for r in scheduling))
        facts = [m["content"] + ("" if m["confidence"] >= 0.9 else " (inferred, not certain)")
                 for m in memories if m["category"] == "fact"]
        if facts:
            sections.append("What you know about the user (ask if something seems wrong; the why_do_you_believe "
                            "tool says where a fact came from):\n" + "\n".join(f"- {f}" for f in facts[:50]))
        return "\n\n".join(sections)

    def _summary(self, conversation_id: str, dropped: list[dict], turn_id: str) -> tuple[str | None, str]:
        """The stored summary of the dropped part, extended if more has dropped out since. Never fails the turn."""
        if not dropped:
            return None, "none needed"
        saved = self.store.llm.summary(conversation_id)
        if saved and saved["upto_message_id"] == dropped[-1]["id"]:
            return saved["summary"], "reused"
        ids = [m["id"] for m in dropped]
        new_part = dropped[ids.index(saved["upto_message_id"]) + 1:] if saved and saved["upto_message_id"] in ids \
            else dropped
        instructions, version, _ = self.prompt("summary")
        earlier = f"Earlier summary:\n{saved['summary']}\n\n" if saved and new_part is not dropped else ""
        settings = self.settings()
        try:
            result = self.gateway.invoke(
                [SystemMessage(instructions), HumanMessage(f"{earlier}Conversation to add:\n\n"
                                                           f"{ctxmod.transcript(new_part)}")],
                model=settings.llm_summary_model, model_reason="the summary model (llm_summary_model)",
                purpose="summary", conversation_id=conversation_id, turn_id=turn_id, prompt_version=version)
        except GatewayError as exc:
            observability.record("assistant.summary_failed", "error", conversation_id=conversation_id,
                                 error=exc.code)
            return (saved["summary"] if saved else None), "could not be updated (no model available)"
        text = message_text(result.message).strip()
        self.store.llm.save_summary(conversation_id, {"upto_message_id": dropped[-1]["id"],
                                                      "messages_covered": len(dropped), "summary": text,
                                                      "model": result.model, "request_id": result.request_id})
        return text, "updated"

    def _system_prompt(self, name, prompt_text, summary, important, now_local) -> str:
        parts = [prompt_text]
        about = self._about_user(name)
        if about:
            parts.append("# About the user\n" + about)
        if summary:
            parts.append("# Earlier in this conversation (summary)\n" + summary)
        if important:
            parts.append("# The user's own words earlier in this conversation (keep to them unless they "
                         "changed their mind later)\n" + "\n".join(f"- {line}" for line in important))
        parts.append(f"# Now\n{now_local:%A %d %B %Y, %H:%M} ({now_local.tzinfo})")
        return "\n\n".join(parts)

    # ---------------- the turn ----------------

    def chat(self, name: str, text: str, conversation_id: str | None = None, *, model: str | None = None,
             confirm_model: bool = False, on_chunk=None, cancel: threading.Event | None = None) -> dict:
        self.spec(name)
        trust = getattr(self.services, "trust", None)
        if trust is not None:
            trust.spend_check(name)          # UI M8: a spend rule may stop or ask before any model call
        text = (text or "").strip()
        if not text:
            raise InvalidInput("message: say something")
        if len(text) > MAX_MESSAGE_CHARS:
            raise InvalidInput(f"message: at most {MAX_MESSAGE_CHARS} characters")
        warnings = []
        # A key pasted into the chat is masked before it is stored or sent to any model.
        self.catalog.register_keys()
        masked = redact_text(text)
        if masked != text:
            warnings.append({"kind": "secret_masked", "message": "something that looks like a key or password "
                             "was replaced by *** before your message was saved or sent"})
            text = masked
        model_reason = None
        if model:
            current, _ = self.catalog.model_for(name)
            warnings += self.catalog.require_usable(current, model, confirm_model)
            model_reason = "asked for in this request"
        settings = self.settings()
        conversations = self.store.conversations

        with storage_errors():
            if conversation_id is None:
                conversation_id = conversations.create({"title": text[:60]})["id"]
            history = conversations.messages(conversation_id)
            # The same message sent again right after it got no answer (a retry): do not save it twice.
            if not (history and history[-1]["role"] == "user" and history[-1]["content"] == text):
                history.append(conversations.add_message(conversation_id, "user", text))

        turn_id = new_id()
        prompt_text, prompt_version, _ = self.prompt(name)
        self.store.llm.record_prompt_version(name, prompt_version, prompt_text)
        kept, dropped = ctxmod.fit(history, settings.llm_context_tokens)
        summary, summary_state = self._summary(conversation_id, dropped, turn_id)
        important = ctxmod.important_lines(dropped)
        zone = ZoneInfo(settings.timezone)
        now = self.services.clock.now().astimezone(UTC)
        previous_actions = [a for m in history if m["role"] == "assistant"
                            for a in (m.get("data") or {}).get("actions") or []]
        tool_ctx = ToolContext(self.services, name, settings.timezone, now, conversation_id, previous_actions,
                               user_text=text)
        tools = self._tools(name, tool_ctx)
        system = self._system_prompt(name, prompt_text, summary, important, now.astimezone(zone))
        # UI M8: personal details are replaced by labels in everything that leaves the machine
        hide = (lambda t: trust.vault.mask(conversation_id, t)) if trust is not None else (lambda t: t)
        hidden_before = len(trust.store.hidden(conversation_id)) if trust is not None else 0
        system = hide(system)
        messages = []
        for message in kept:
            if message["role"] == "user":
                messages.append(HumanMessage(hide(message["content"])))
            else:
                notes = ctxmod.action_notes(message)
                messages.append(AIMessage(hide(message["content"] + (f"\n{notes}" if notes else ""))))
        if trust is not None:
            hidden_now = trust.store.hidden(conversation_id)
            if [i for i in hidden_now if not i["unhidden"]]:
                warnings.append({"kind": "details_hidden", "message": f"{len(hidden_now)} personal detail(s) were "
                                 f"replaced by labels before anything was sent; they are put back in the answer",
                                 "new": len(hidden_now) - hidden_before})
            if on_chunk is not None:
                shown = on_chunk
                on_chunk = lambda piece: shown(trust.vault.unmask(conversation_id, piece))  # noqa: E731
        explanation = {"history_messages": len(history), "sent_messages": len(kept), "dropped_messages": len(dropped),
                       "summary": summary_state, "kept_sentences": len(important), "tools": len(tools),
                       "system_prompt_tokens": ctxmod.estimate_tokens(system),
                       "history_tokens": sum(ctxmod.message_tokens(m) for m in kept)}
        chat_model = GatewayChatModel(gateway=self.gateway, model=model, model_reason=model_reason, assistant=name,
                                      conversation_id=conversation_id, turn_id=turn_id, prompt_version=prompt_version,
                                      on_chunk=on_chunk, cancel=cancel, explanation=explanation)
        agent = create_agent(chat_model, tools, system_prompt=system, name=f"{name}_assistant")
        try:
            with observability.track("assistant.turn", assistant=name, conversation_id=conversation_id,
                                     turn_id=turn_id) as extra:
                result = agent.invoke({"messages": messages},
                                      config={"recursion_limit": 2 * MAX_MODEL_CALLS_PER_TURN + 1})
                extra["cost_usd"] = float(sum((Decimal(r.cost_usd) for r in chat_model.results), Decimal(0)))
        except GatewayError as exc:
            self._save_partial(conversation_id, name, turn_id, prompt_version, tool_ctx, chat_model, exc)
            details = {"tried": exc.tried, "request_id": exc.request_id, "conversation_id": conversation_id,
                       "actions": tool_ctx.actions}
            if isinstance(exc, AllModelsFailed):
                raise LLMUnavailable(exc.message, **details) from None
            if isinstance(exc, StoppedByUser):
                raise LLMRequestRejected("stopped by the user", **details) from None
            raise LLMRequestRejected(exc.message, **details) from None

        final = next((m for m in reversed(result["messages"]) if isinstance(m, AIMessage)), None)
        reply = redact_text(message_text(final).strip()) if final is not None else ""
        if trust is not None:
            reply = trust.vault.unmask(conversation_id, reply)
        if not reply:
            reply = "Done." if tool_ctx.actions else "(no answer)"
        return self._save_reply(conversation_id, name, turn_id, prompt_version, tool_ctx, chat_model, reply,
                                warnings, explanation)

    def _turn_data(self, name, turn_id, prompt_version, tool_ctx, chat_model) -> dict:
        results = chat_model.results
        cost = sum((Decimal(r.cost_usd) for r in results), Decimal(0))
        models = list(dict.fromkeys(r.model for r in results))
        return {"assistant": name, "turn_id": turn_id, "prompt_version": prompt_version,
                "models": models, "model": models[-1] if models else None,
                "fallback_used": any(r.fallback_used for r in results),
                "request_ids": [r.request_id for r in results], "model_calls": len(results),
                "cost_usd": money(cost), "actions": tool_ctx.actions,
                "would_do": tool_ctx.would_do, "waiting_for_approval": tool_ctx.waiting}

    @staticmethod
    def _sources(tool_ctx, reply: str, warnings: list) -> dict:
        """M6: which numbered sources the model was given, which it cited, and citations that point nowhere."""
        searches = {"searches": tool_ctx.searches} if tool_ctx.searches else {}
        if not tool_ctx.sources:
            return {**searches, "sources": [], "cited": [], "conflicts": tool_ctx.conflicts} if searches else {}
        given = {s["n"] for s in tool_ctx.sources}
        cited = sorted({int(n) for n in _CITATION.findall(reply)})
        unknown = [n for n in cited if n not in given]
        if unknown:
            warnings.append({"kind": "unknown_citation", "message": f"the answer cites [S{unknown[0]}], which no "
                             "tool returned: treat that part with care"})
        if not cited and "not" not in reply.lower():
            warnings.append({"kind": "uncited", "message": "documents were searched but the answer cites none of them"})
        sources = [{k: v for k, v in s.items() if k != "key"} | {"cited": s["n"] in cited} for s in tool_ctx.sources]
        return {**searches, "sources": sources, "cited": [n for n in cited if n in given],
                "conflicts": tool_ctx.conflicts}

    def _save_reply(self, conversation_id, name, turn_id, prompt_version, tool_ctx, chat_model, reply, warnings,
                    explanation) -> dict:
        data = self._turn_data(name, turn_id, prompt_version, tool_ctx, chat_model)
        data.update(self._sources(tool_ctx, reply, warnings))
        if self.store.llm.summary(conversation_id):
            data["summary_used"] = True
        message = self.store.conversations.add_message(conversation_id, "assistant", reply, data=data)
        try:                                     # M7: learn lasting facts from this conversation, a little later
            self.services.memories.queue_learning(conversation_id)
        except Exception:                        # noqa: BLE001 - learning must never break a reply
            logger.warning("could not queue memory learning for %s", conversation_id, exc_info=True)
        return {"conversation_id": conversation_id, "message_id": message["id"], "reply": reply,
                "warnings": warnings, "context": explanation, **data}

    def _save_partial(self, conversation_id, name, turn_id, prompt_version, tool_ctx, chat_model, exc) -> None:
        """No model could finish the turn. If changes were already made, keep a note of them (offline record)."""
        if not tool_ctx.actions:
            return
        data = self._turn_data(name, turn_id, prompt_version, tool_ctx, chat_model) | {"failed": exc.code}
        done = "; ".join(a["summary"] for a in tool_ctx.actions)
        self.store.conversations.add_message(conversation_id, "assistant",
                                             f"(I could not finish: {exc.message}) Changes made: {done}.", data=data)

    # ---------------- reading (works offline: no model involved) ----------------

    def conversation(self, conversation_id: str) -> dict:
        with storage_errors():
            conversation = self.store.conversations.get(conversation_id)
            messages = self.store.conversations.messages(conversation_id)
        feedback = self.store.llm.feedback([m["id"] for m in messages if m["role"] == "assistant"])
        for message in messages:
            if message["id"] in feedback:
                message["feedback"] = {k: feedback[message["id"]][k] for k in ("rating", "comment")}
        summary = self.store.llm.summary(conversation_id)
        return {**conversation, "messages": messages,
                "summary": summary["summary"] if summary else None}
