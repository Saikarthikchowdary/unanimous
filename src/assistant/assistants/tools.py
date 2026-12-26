"""The tools the assistants may use. Every change goes through the services built in M3 (the same
rules, history, hooks and version checks as the API), with actor "assistant:<name>".

Guarantees that do not depend on the model behaving:
* AMBIGUOUS: when the words given match more than one event or task ("the report" with three
  reports), the tool changes nothing and lists them, so the model has to ask.
* BLOCKED: a new or moved event that breaks a scheduling rule is refused unless override_rule=true.
* Every change is written down (ToolContext.actions -> the reply's data), so undo_last_change can
  reverse it - also in a later turn, also after a restart - and it can be read offline.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from langchain_core.tools import StructuredTool

from assistant.assistants import rules
from assistant.redact import redact_text
from assistant.services.errors import Conflict, PreconditionFailed, ServiceError
from assistant.timephrases import parse_phrase

STOP_WORDS = {"the", "a", "an", "my", "our", "that", "this"}
MAX_LISTED = 30


class ToolProblem(Exception):
    pass


@dataclass
class ToolContext:
    services: object
    assistant: str
    timezone: str
    now: datetime
    conversation_id: str | None = None
    previous_actions: list = field(default_factory=list)     # from earlier turns, oldest first
    actions: list = field(default_factory=list)              # made in this turn
    sources: list = field(default_factory=list)              # M6: [S1], [S2]... handed to the model
    conflicts: list = field(default_factory=list)            # M6: contradictions shown to the model
    searches: list = field(default_factory=list)             # UI M6: each document search and whether it found enough
    user_text: str = ""                                      # M7: the user's words this turn (a memory's source)
    would_do: list = field(default_factory=list)             # UI M8: dry run - what would have been done
    waiting: list = field(default_factory=list)              # UI M8: actions waiting for the user's approval
    approved: bool = False                                   # UI M8: running an action the user approved

    @property
    def actor(self) -> str:
        return f"assistant:{self.assistant}"[:50]

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def record(self, op: str, kind: str, record: dict, summary: str, before_version: int | None = None,
               **extra) -> None:
        self.actions.append({"uid": uuid.uuid4().hex[:12], "op": op, "kind": kind, "id": record.get("id"),
                             "before_version": before_version, "after_version": record.get("version"),
                             "summary": summary, **extra})

    # ---- helpers ----

    def when(self, text: str | None) -> datetime | None:
        if text is None or not str(text).strip():
            return None
        text = str(text).strip()
        try:
            moment = datetime.fromisoformat(text)
            return moment if moment.tzinfo else moment.replace(tzinfo=self.zone)
        except ValueError:
            pass
        parsed = parse_phrase(text, self.now, self.timezone)
        if parsed is None:
            raise ToolProblem(f"I could not read the time {text!r}; use an exact one such as "
                              f"{self.now.astimezone(self.zone):%Y-%m-%d}T15:00")
        return parsed["at"]

    def local(self, moment) -> str:
        if isinstance(moment, str):
            moment = datetime.fromisoformat(moment)
        return moment.astimezone(self.zone).strftime("%a %d %b %Y %H:%M")


def _words(query: str) -> list[str]:
    return [w for w in query.lower().replace("'", " ").replace('"', " ").split() if w not in STOP_WORDS]


def resolve(items: list[dict], query: str, label: str, describe) -> dict:
    """The one item the user means - or a ToolProblem that says NOT FOUND or AMBIGUOUS."""
    query = (query or "").strip()
    for item in items:
        if item["id"] == query:
            return item
    exact = [i for i in items if i["title"].strip().lower() == query.lower()]
    if len(exact) == 1:
        return exact[0]
    words = _words(query)
    matches = [i for i in items if words and all(w in i["title"].lower() for w in words)]
    if not matches:
        raise ToolProblem(f"NOT FOUND: no {label} matches {query!r}. Look it up with the find tool, or ask the user.")
    if len(matches) > 1:
        listed = "\n".join(f"- {describe(i)}" for i in matches[:MAX_LISTED])
        raise ToolProblem(f"AMBIGUOUS: {len(matches)} {label}s match {query!r}:\n{listed}\n"
                          f"Ask the user which one they mean. Change nothing until they say.")
    return matches[0]


def safely(function):
    """Tools never raise into the agent: problems come back as text the model can act on."""
    def run(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ToolProblem as exc:
            return str(exc)
        except (Conflict, PreconditionFailed) as exc:
            return f"CHANGED MEANWHILE: {exc.message}. Look it up again before changing it."
        except ServiceError as exc:
            return f"ERROR: {exc.message}"
    run.__name__ = function.__name__
    run.__doc__ = function.__doc__
    run.__annotations__ = function.__annotations__
    run.__wrapped__ = function
    return run


def _tool(function) -> StructuredTool:
    return StructuredTool.from_function(func=safely(function), name=function.__name__,
                                        description=(function.__doc__ or "").strip())


# ---------------------------------------------------------------- calendar

def calendar_tools(ctx: ToolContext, read_only: bool = False) -> list[StructuredTool]:
    calendar = ctx.services.calendar

    def describe_event(event: dict) -> str:
        repeats = " (repeats)" if event.get("recurrence") else ""
        return f"{event['id']} | {event['title']} | starts {ctx.local(event['start_at'])}{repeats}"

    def all_events() -> list[dict]:
        return calendar.list_items(limit=100_000)

    def rule_check(start: datetime, override_rule: bool) -> None:
        broken = rules.rule_violations(ctx.services.memories.by_category("scheduling_rule"), start.astimezone(ctx.zone))
        if broken and not override_rule:
            raise ToolProblem(f"BLOCKED: {ctx.local(start)} breaks the user's rule: " + "; ".join(
                repr(r) for r in broken) + ". Tell the user; use override_rule=true only if they "
                                           "clearly ask for an exception this time.")

    def clash_note(event: dict) -> str:
        clashes = calendar.clashes_for(event)
        if not clashes:
            return ""
        others = {c["second"]["title"] if c["first"]["event_id"] == event["id"] else c["first"]["title"]
                  for c in clashes}
        return f" Note: it overlaps with {', '.join(sorted(others)[:3])}."

    def find_events(text: str = "", start: str | None = None, days: int = 14) -> str:
        """List calendar events (each occurrence of repeating ones) from `start` (default: now) for
        `days` days, whose title contains all the words in `text` (empty: all). Shows ids and occurrence keys."""
        begin = ctx.when(start) or ctx.now - timedelta(hours=12)
        days = max(1, min(int(days), 366))
        found = calendar.occurrences(begin, begin + timedelta(days=days))
        words = _words(text)
        found = [o for o in found if all(w in o["title"].lower() for w in words)]
        if not found:
            return "No events found."
        lines = [f"{o['event_id']} | {o['title']} | {ctx.local(o['start_at'])} - "
                 f"{o['end_at'].astimezone(ctx.zone):%H:%M}"
                 + (f" | occurrence={o['occurrence']} (repeats)" if o["recurring"] else "")
                 + (f" | at {o['location']}" if o.get("location") else "") for o in found[:MAX_LISTED]]
        more = f"\n(+{len(found) - MAX_LISTED} more)" if len(found) > MAX_LISTED else ""
        return "\n".join(lines) + more

    def create_event(title: str, start: str, end: str | None = None, location: str = "",
                     override_rule: bool = False) -> str:
        """Create an event. start/end: exact local times like 2026-03-09T15:00 (end defaults to one hour later)."""
        begin = ctx.when(start)
        finish = ctx.when(end) or begin + timedelta(hours=1)
        rule_check(begin, override_rule)
        event = calendar.create({"title": title, "start_at": begin, "end_at": finish, "timezone": ctx.timezone,
                                 "location": location}, actor=ctx.actor)
        ctx.record("create", "event", event, f"created '{title}' on {ctx.local(begin)}")
        return f"Created '{title}' on {ctx.local(begin)} (id {event['id']}).{clash_note(event)}"

    def move_event(event: str, new_start: str, new_end: str | None = None, occurrence: str | None = None,
                   whole_series: bool = False, override_rule: bool = False) -> str:
        """Move an event (by id, or by words of its title) to new_start (exact local time). The length
        stays the same unless new_end is given. For a repeating event, give `occurrence` (from
        find_events) to move one meeting, or whole_series=true to move them all."""
        current = resolve(all_events(), event, "event", describe_event)
        begin = ctx.when(new_start)
        length = current["end_at"] - current["start_at"]
        finish = ctx.when(new_end) or begin + length
        rule_check(begin, override_rule)
        if current.get("recurrence") and not occurrence and not whole_series:
            raise ToolProblem(f"REPEATS: '{current['title']}' is a repeating event. Ask whether to move one "
                              "meeting (give occurrence=... from find_events) or the whole series.")
        if occurrence:
            saved = calendar.move_occurrence(current["id"], occurrence, begin, finish, current["version"],
                                             actor=ctx.actor)
            what = f"moved the {occurrence[:10]} '{current['title']}' to {ctx.local(begin)}"
        else:
            saved = calendar.update(current["id"], {"start_at": begin, "end_at": finish}, current["version"],
                                    actor=ctx.actor)
            what = f"moved '{current['title']}' from {ctx.local(current['start_at'])} to {ctx.local(begin)}"
        ctx.record("update", "event", saved, what, before_version=current["version"])
        return what[0].upper() + what[1:] + "." + clash_note(saved)

    def cancel_event(event: str, occurrence: str | None = None, whole_series: bool = False) -> str:
        """Cancel an event (it goes to the trash and can be brought back). For a repeating event give
        `occurrence` to cancel one meeting, or whole_series=true."""
        current = resolve(all_events(), event, "event", describe_event)
        if current.get("recurrence") and not occurrence and not whole_series:
            raise ToolProblem(f"REPEATS: '{current['title']}' is a repeating event. Ask whether to cancel one "
                              "meeting (occurrence=...) or the whole series.")
        if occurrence:
            saved = calendar.cancel_occurrence(current["id"], occurrence, current["version"], actor=ctx.actor)
            what = f"cancelled the {occurrence[:10]} '{current['title']}'"
            ctx.record("update", "event", saved, what, before_version=current["version"])
        else:
            saved = calendar.delete(current["id"], current["version"], actor=ctx.actor)
            what = f"cancelled '{current['title']}' (in the trash)"
            ctx.record("delete", "event", saved, what, before_version=current["version"])
        return what[0].upper() + what[1:] + "."

    if read_only:
        return [_tool(find_events)]
    return [_tool(f) for f in (find_events, create_event, move_event, cancel_event)]


# ---------------------------------------------------------------- tasks

def task_tools(ctx: ToolContext, read_only: bool = False) -> list[StructuredTool]:
    tasks = ctx.services.tasks

    def describe_task(task: dict) -> str:
        due = f" | due {ctx.local(task['due_at'])}" if task.get("due_at") else ""
        return f"{task['id']} | {task['title']} | {task['status']} | {task['priority']}{due}"

    def all_tasks(status=None) -> list[dict]:
        items = tasks.list_items(limit=100_000)
        if status == "open":
            return [t for t in items if t["status"] != "done"]
        if status == "done":
            return [t for t in items if t["status"] == "done"]
        return items

    def find_tasks(text: str = "", include_done: bool = False) -> str:
        """List tasks whose title contains all the words in `text` (empty: all), with ids, status and due dates."""
        words = _words(text)
        found = [t for t in all_tasks(None if include_done else "open")
                 if all(w in t["title"].lower() for w in words)]
        found.sort(key=lambda t: (t["due_at"] is None, t["due_at"] or ctx.now))
        if not found:
            return "No tasks found."
        more = f"\n(+{len(found) - MAX_LISTED} more)" if len(found) > MAX_LISTED else ""
        return "\n".join(describe_task(t) for t in found[:MAX_LISTED]) + more

    def create_task(title: str, due: str | None = None, priority: str = "normal", notes: str = "") -> str:
        """Create a task. due: exact local time like 2026-03-09T17:00 (optional).
        priority: low, normal, high or urgent."""
        values = {"title": title, "priority": priority, "notes": notes}
        if due:
            values["due_at"] = ctx.when(due)
        task = tasks.create(values, actor=ctx.actor)
        when = f", due {ctx.local(values['due_at'])}" if due else ""
        ctx.record("create", "task", task, f"created task '{title}'{when}")
        return f"Created task '{title}'{when} (id {task['id']})."

    def update_task(task: str, title: str | None = None, due: str | None = None, priority: str | None = None,
                    notes: str | None = None) -> str:
        """Change a task (by id or words of its title): title, due (exact local time), priority or notes."""
        current = resolve(all_tasks(), task, "task", describe_task)
        changes = {k: v for k, v in (("title", title), ("priority", priority), ("notes", notes)) if v is not None}
        if due is not None:
            changes["due_at"] = ctx.when(due)
        if not changes:
            raise ToolProblem("Nothing to change was given.")
        saved = tasks.update(current["id"], changes, current["version"], actor=ctx.actor)
        what = f"changed task '{current['title']}' ({', '.join(sorted(changes))})"
        ctx.record("update", "task", saved, what, before_version=current["version"])
        return what[0].upper() + what[1:] + "."

    def complete_task(task: str) -> str:
        """Mark an open task as done (by id or words of its title)."""
        current = resolve(all_tasks("open"), task, "open task", describe_task)
        saved = tasks.complete(current["id"], current["version"], actor=ctx.actor)
        ctx.record("update", "task", saved, f"completed task '{current['title']}'", before_version=current["version"])
        return f"Marked '{current['title']}' as done."

    def reopen_task(task: str) -> str:
        """Open a finished task again (by id or words of its title)."""
        current = resolve(all_tasks("done"), task, "finished task", describe_task)
        saved = tasks.reopen(current["id"], current["version"], actor=ctx.actor)
        ctx.record("update", "task", saved, f"reopened task '{current['title']}'", before_version=current["version"])
        return f"Reopened '{current['title']}'."

    def delete_task(task: str) -> str:
        """Delete a task (it goes to the trash and can be brought back)."""
        current = resolve(all_tasks(), task, "task", describe_task)
        saved = tasks.delete(current["id"], current["version"], actor=ctx.actor)
        ctx.record("delete", "task", saved, f"deleted task '{current['title']}' (in the trash)",
                   before_version=current["version"])
        return f"Deleted '{current['title']}' (it is in the trash)."

    if read_only:
        return [_tool(find_tasks)]
    return [_tool(f) for f in (find_tasks, create_task, update_task, complete_task, reopen_task, delete_task)]


# ---------------------------------------------------------------- memory

def memory_tools(ctx: ToolContext) -> list[StructuredTool]:
    memories = ctx.services.memories

    def describe_memory(memory: dict) -> str:
        extra = f" | {memory['status']}" if memory["status"] != "active" else ""
        return (f"{memory['id']} | {memory['category']} | {memory['content']} | confidence "
                f"{memory['confidence']:.0%}{extra}")

    def remember(text: str, category: str = "fact", subject: str = "") -> str:
        """Remember something lasting about the user. category: fact, preference (how they like answers
        or things done), scheduling_rule (a rule about their time, e.g. 'never schedule anything on
        Fridays'), or style:<assistant> (a preference for one assistant only). subject: 2-4 words naming
        what it is about (e.g. 'home city'), so a later change replaces it."""
        text = redact_text(text.strip())                       # never remember a key
        if category == "scheduling_rule" and not rules.blocked_days(text):
            raise ToolProblem("NOT SAVED: scheduling rules must name days of the week to keep free, e.g. "
                              "'never schedule anything on Fridays'. Save other wishes as a preference.")
        saved, message = memories.remember(text, category, actor=ctx.actor, conversation_id=ctx.conversation_id,
                                           quote=ctx.user_text, subject=subject)
        if saved is not None and message.startswith("Remembered"):
            ctx.record("create", "memory", saved, f"remembered ({category}): {text}")
        return message

    def forget(text: str, for_good: bool = False) -> str:
        """Forget something remembered earlier (by id or words of it), e.g. when the user takes it back.
        for_good=true only when the user says they want it gone completely and never learned again."""
        items = [{**m, "title": m["content"]} for m in memories.known()]
        current = resolve(items, text, "memory", describe_memory)
        if for_good:
            memories.forget(current["id"], current["version"], forever=True, actor=ctx.actor)
            return "Forgotten for good: deleted with its history, and it will not be learned again."
        saved = memories.delete(current["id"], current["version"], actor=ctx.actor)
        ctx.record("delete", "memory", saved, f"forgot: {current['content']}", before_version=current["version"])
        return f"Forgotten: {current['content']}"

    def list_memories() -> str:
        """Everything remembered about the user, with ids, categories, confidence and status."""
        items = memories.known()
        return "\n".join(describe_memory(m) for m in items[:100]) if items else "Nothing remembered yet."

    def why_do_you_believe(text: str) -> str:
        """Explain where a remembered fact came from, how sure it is and why (by id or words of it).
        Use it when the user asks 'why do you think...' or 'where did you get that'."""
        items = [{**m, "title": m["content"]} for m in memories.known()]
        current = resolve(items, text, "memory", describe_memory)
        return memories.why(current["id"])["answer"]

    return [_tool(f) for f in (remember, forget, list_memories, why_do_you_believe)]


# ---------------------------------------------------------------- undo

def undo_tool(ctx: ToolContext) -> StructuredTool:
    services = {"event": ctx.services.calendar, "task": ctx.services.tasks, "memory": ctx.services.memories}

    def undo_last_change() -> str:
        """Undo the most recent change made in this conversation (e.g. when the user changes their mind).
        Calling it again right after undoes the undo."""
        history = ctx.previous_actions + ctx.actions
        undone = {a.get("undoes") for a in history}
        candidates = [a for a in reversed(history) if a["uid"] not in undone]
        if not candidates:
            raise ToolProblem("Nothing to undo in this conversation.")
        action = candidates[0]
        service = services[action["kind"]]
        if action["op"] in ("create", "undelete"):                     # it exists now: take it away again
            current = service.get(action["id"])
            saved, op = service.delete(action["id"], "*", actor=ctx.actor), "delete"
        elif action["op"] == "delete":                                  # it is in the trash: bring it back
            current = None
            saved, op = service.undelete(action["id"], actor=ctx.actor), "undelete"
        else:                                                           # changed: put the earlier version back
            current = service.get(action["id"])
            saved, op = service.restore_version(action["id"], action["before_version"], "*", actor=ctx.actor), "update"
        ctx.record(op, action["kind"], saved, f"undid: {action['summary']}",
                   before_version=current["version"] if current else None, undoes=action["uid"])
        return f"Undone: {action['summary']}."

    return _tool(undo_last_change)
