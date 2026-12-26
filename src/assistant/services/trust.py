"""UI M8: who may do what, what they did, and leaving with or erasing your data.

Rules are settings, not code. Each says who (an assistant or everyone), the action (read, write,
delete, send, spend), where (a pattern: "tasks", "calendar", "memory", a folder path, "models",
or "*" for anything) and the decision: allow, ask first, or block. When several rules match, the
strictest wins (block > ask > allow); when none matches, the action is allowed (what earlier
milestones did). The first time the rules are read, five safe defaults are written.

Every write or delete an assistant attempts is checked first (AssistantService wraps its tools):
  block   -> refused, the model is told why;
  dry run -> not done, written down as "would do";
  ask     -> not done yet: an approval waits for the user and runs the action if approved before it
             expires (a missed approval counts as Deny);
  allow   -> done.
Every decision goes into the audit record (storage/trust.py: a hash chain that Verify checks).
"""

import fnmatch
import json
import shutil
import sqlite3
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import text

from assistant.domain import utc_now
from assistant.redact import redact, redact_text
from assistant.services.errors import Conflict, InvalidInput, NotFound, PreconditionFailed
from assistant.services.privacy import MAY_UNHIDE, PrivacyVault
from assistant.storage.errors import NotFoundError

ACTIONS = {
    "read": "Read",
    "write": "Create and change",
    "delete": "Delete",
    "send": "Send to other people",
    "spend": "Spend on models",
}
DECISIONS = {"allow": "Allow", "ask": "Ask first", "block": "Block"}
STRICTNESS = {"allow": 0, "ask": 1, "block": 2}
RISK = {"read": "low", "write": "low", "delete": "medium", "send": "medium", "spend": "medium"}

DEFAULT_RULES = [
    {"id": "R1", "who": "*", "action": "read", "where": "*", "decision": "allow", "limit_usd": None},
    {"id": "R2", "who": "*", "action": "write", "where": "*", "decision": "allow", "limit_usd": None},
    {"id": "R3", "who": "*", "action": "send", "where": "*", "decision": "ask", "limit_usd": None},
    {"id": "R4", "who": "tasks", "action": "delete", "where": "tasks", "decision": "ask", "limit_usd": None},
    {"id": "R5", "who": "*", "action": "spend", "where": "models", "decision": "ask", "limit_usd": "2.00"},
]
DEFAULT_TIMEOUT = 300

# which tool does what, to what
TOOL_ACTIONS = {
    "create_event": ("write", "calendar"), "move_event": ("write", "calendar"),
    "cancel_event": ("delete", "calendar"),
    "create_task": ("write", "tasks"), "update_task": ("write", "tasks"), "complete_task": ("write", "tasks"),
    "reopen_task": ("write", "tasks"), "delete_task": ("delete", "tasks"),
    "remember": ("write", "memory"), "forget": ("delete", "memory"),
    "undo_last_change": ("write", "undo"),
}
PREVIEW = {
    "create_event": "Create event “{title}” · {start}", "move_event": "Move event “{event}” to {new_start}",
    "cancel_event": "Cancel event “{event}”", "create_task": "Add task “{title}”",
    "update_task": "Change task “{task}”", "complete_task": "Complete task “{task}”",
    "reopen_task": "Reopen task “{task}”", "delete_task": "Delete task “{task}”",
    "remember": "Remember “{text}”", "forget": "Forget “{text}”", "undo_last_change": "Undo the last change",
}
CONFIRM_WORD = "ERASE"
KEEP_TABLES = {"alembic_version", "table_versions", "llm_providers", "llm_models", "llm_state"}
NOT_EXPORTED = {"kb_chunks", "idempotency_keys", "trust_state", "hidden_items"} | KEEP_TABLES


def preview_of(tool: str, args: dict) -> str:
    template = PREVIEW.get(tool, tool.replace("_", " "))
    try:
        return template.format(**{k: v for k, v in args.items() if v is not None})
    except (KeyError, IndexError):
        return template.split(" “")[0]


def rule_text(rule: dict) -> str:
    who = "All assistants" if rule["who"] == "*" else f"{rule['who'].capitalize()} assistant"
    if rule["action"] == "spend":
        what = f"spending more than ${rule.get('limit_usd')} per day"
    else:
        what = f"{ACTIONS[rule['action']].lower()} {'anything' if rule['where'] in ('*', 'anything') else rule['where']}"
    return f"{rule['id']} · {who}: {what} → {DECISIONS[rule['decision']]}"


class TrustService:
    def __init__(self, services, settings_provider):
        self.services = services
        self.store = services.store.trust
        self.settings = settings_provider
        self.vault = PrivacyVault(self.store)

    # ---------------- audit ----------------
    def audit(self, actor: str, action: str, target: str = "", decision: str = "done", rule: str = "",
              **details) -> dict:
        # nothing secret-looking is ever written to the record (it cannot be edited afterwards)
        entry = self.store.audit_add(actor, redact_text(action), redact_text(target), decision, rule,
                                     redact(details))
        if self.services.hub is not None:
            self.services.hub.publish("audit", str(entry["id"]), "added", {"decision": decision})
        return entry

    # ---------------- rules ----------------
    def rules(self) -> dict:
        saved = self.store.get_state("rules")
        if saved is None:
            saved = {"rules": DEFAULT_RULES, "approval_timeout_seconds": DEFAULT_TIMEOUT, "version": 1,
                     "changed_at": utc_now().isoformat()}
            self.store.put_state("rules", saved)
        return saved

    def view_rules(self) -> dict:
        saved = self.rules()
        rules = [{**r, "text": rule_text(r)} for r in saved["rules"]]
        spend = [r for r in saved["rules"] if r["action"] == "spend"]
        return {**saved, "rules": rules, "actions": ACTIONS, "decisions": DECISIONS,
                "assistants": self.assistant_names(),
                "summary": {"daily_spend_limit_usd": min((r["limit_usd"] for r in spend), key=Decimal,
                                                         default=None),
                            "folders": self.services.boundary.names()}}

    def assistant_names(self) -> list[str]:
        from assistant.assistants.service import ASSISTANTS

        return list(ASSISTANTS) + ["meeting", "presentation", "email", "knowledge"]

    def check_rule(self, rule: dict) -> dict:
        """Field -> what is wrong (empty: the rule is fine)."""
        problems = {}
        if rule.get("who") not in ["*", *self.assistant_names()]:
            problems["who"] = "Choose an assistant, or all assistants."
        if rule.get("action") not in ACTIONS:
            problems["action"] = f"Choose one of: {', '.join(ACTIONS)}."
        if rule.get("decision") not in DECISIONS:
            problems["decision"] = "Choose Allow, Ask first or Block."
        where = str(rule.get("where") or "").strip()
        if not where:
            problems["where"] = "Say where: a folder, tasks, calendar, memory, models, or * for anything."
        elif where.count("[") != where.count("]") or where.find("]") < where.find("["):
            problems["where"] = "This pattern is not valid. Close the bracket or remove it."
        elif len(where) > 300:
            problems["where"] = "At most 300 characters."
        if rule.get("action") == "spend":
            try:
                if Decimal(str(rule.get("limit_usd"))) <= 0:
                    raise InvalidOperation
            except (InvalidOperation, ValueError):
                problems["limit_usd"] = "Give the daily amount in dollars, for example 2.00."
        return problems

    def _clean(self, rule: dict) -> dict:
        limit = rule.get("limit_usd")
        return {"id": str(rule.get("id") or ""), "who": rule["who"], "action": rule["action"],
                "where": str(rule["where"]).strip(), "decision": rule["decision"],
                "limit_usd": str(Decimal(str(limit)).quantize(Decimal("0.01"))) if rule["action"] == "spend" else None}

    def save_rules(self, rules: list[dict], timeout: int | None, version: int | None) -> dict:
        current = self.rules()
        if version is None:
            raise PreconditionFailed("send If-Match with the rules' version")
        if version != current["version"]:
            raise PreconditionFailed("the rules were changed meanwhile: reload them", current=current["version"])
        problems = []
        for index, rule in enumerate(rules):
            for field, problem in self.check_rule(rule).items():
                problems.append({"field": f"{rule.get('id') or index}.{field}", "problem": problem})
        if problems:
            raise InvalidInput("some rules are not valid", problems=problems)
        cleaned, used = [], set()
        for rule in rules:
            rule = self._clean(rule)
            if not rule["id"] or rule["id"] in used:
                rule["id"] = f"R{max([int(r['id'][1:]) for r in cleaned if r['id'][1:].isdigit()] + [len(rules)]) + 1}"
            used.add(rule["id"])
            cleaned.append(rule)
        timeout = timeout or current.get("approval_timeout_seconds", DEFAULT_TIMEOUT)
        if not 30 <= timeout <= 3600:
            raise InvalidInput("approval_timeout_seconds: between 30 and 3600")
        saved = {"rules": cleaned, "approval_timeout_seconds": timeout, "version": current["version"] + 1,
                 "changed_at": utc_now().isoformat()}
        self.store.put_state("rules", saved)
        self.audit("you", "changed the rules", f"{len(cleaned)} rules", "done",
                   before=[rule_text(r) for r in current["rules"]], after=[rule_text(r) for r in cleaned])
        return self.view_rules()

    @staticmethod
    def _matches(rule: dict, assistant: str, action: str, target: str, spent_today: Decimal | None) -> bool:
        if rule["action"] != action or rule["who"] not in ("*", assistant):
            return False
        if action == "spend":
            return spent_today is not None and spent_today > Decimal(rule.get("limit_usd") or "0")
        where = rule["where"].lower()
        return where in ("*", "anything") or fnmatch.fnmatch(target.lower(), where) \
            or fnmatch.fnmatch(target.lower(), where.rstrip("/\\*") + "*")

    def decide(self, assistant: str, action: str, target: str, *, spent_today: Decimal | None = None,
               rules: list[dict] | None = None) -> dict:
        rules = self.rules()["rules"] if rules is None else rules
        matching = [r for r in rules if self._matches(r, assistant, action, target, spent_today)]
        if not matching:
            return {"decision": "allow", "rule_id": "", "rule": "", "reason": "no rule covers this: allowed"}
        rule = max(matching, key=lambda r: STRICTNESS[r["decision"]])
        return {"decision": rule["decision"], "rule_id": rule["id"], "rule": rule_text(rule),
                "reason": f"{DECISIONS[rule['decision']]} because of {rule['id']}",
                "also_matching": [r["id"] for r in matching if r is not rule]}

    def test_rule(self, rule: dict, sample: dict) -> dict:
        """Try a rule (not saved yet) on a sample action, together with the other saved rules."""
        problems = self.check_rule(rule)
        if problems:
            raise InvalidInput("the rule is not valid",
                               problems=[{"field": f, "problem": p} for f, p in problems.items()])
        if sample.get("action") not in ACTIONS:
            raise InvalidInput(f"sample action: one of {', '.join(ACTIONS)}")
        draft = self._clean({**rule, "id": rule.get("id") or "new"})
        others = [r for r in self.rules()["rules"] if r["id"] != draft["id"]]
        spent = Decimal(str(sample["spent_today_usd"])) if sample.get("spent_today_usd") is not None else None
        result = self.decide(str(sample.get("assistant") or "general"), sample["action"],
                             str(sample.get("target") or ""), spent_today=spent, rules=[*others, draft])
        return {**result, "this_rule_decided": result["rule_id"] == draft["id"]}

    # ---------------- dry run ----------------
    def dry_run(self) -> dict:
        return self.store.get_state("dry_run") or {"on": False, "since": None}

    def set_dry_run(self, on: bool) -> dict:
        value = {"on": bool(on), "since": utc_now().isoformat() if on else None}
        self.store.put_state("dry_run", value)
        self.audit("you", f"turned dry run {'on' if on else 'off'}", "", "done")
        if self.services.hub is not None:
            self.services.hub.publish("trust", "dry_run", "changed", value)
        return value

    def would_do(self, limit: int = 50) -> list[dict]:
        items, _ = self.store.audit_page(decision="would_do", limit=limit)
        return [self._entry(e) for e in items]

    # ---------------- the check before every action ----------------
    def gate(self, ctx, tool: str, args: dict, run) -> str:
        """Called by an assistant's tool instead of the tool itself. run(): really do it."""
        action, target = TOOL_ACTIONS[tool]
        actor = f"{ctx.assistant} assistant"
        preview = preview_of(tool, args)
        if getattr(ctx, "approved", False):
            return run()
        decision = self.decide(ctx.assistant, action, target)
        if decision["decision"] == "block":
            self.audit(actor, preview, target, "blocked", decision["rule_id"], rule_text=decision["rule"])
            return (f"BLOCKED by rule {decision['rule_id']}: {decision['rule']}. Nothing was done. Tell the user it "
                    f"is not allowed and that they can change the rule on the Rules screen.")
        if self.dry_run()["on"]:
            self.audit(actor, preview, target, "would_do", decision["rule_id"], tool=tool)
            ctx.would_do.append({"tool": tool, "preview": preview})
            return f"DRY RUN: nothing was changed. This would: {preview}. Tell the user what you would do."
        if decision["decision"] == "ask":
            approval = self.ask(ctx.assistant, tool, action, args, preview, decision, ctx.conversation_id,
                                ctx.user_text)
            ctx.waiting.append({"approval_id": approval["id"], "preview": preview})
            return (f"WAITING FOR APPROVAL ({decision['rule']}): '{preview}' was not done yet. The user is asked "
                    f"to approve it; it happens only if they do. Tell them.")
        result = run()
        changed = result and not result.startswith(("ERROR", "AMBIGUOUS", "CHANGED MEANWHILE", "BLOCKED"))
        self.audit(actor, preview, target, "allowed" if changed else "failed", decision["rule_id"],
                   result=result[:300])
        return result

    def spend_check(self, assistant: str) -> None:
        """Before a turn: has this assistant spent more today than a rule allows?"""
        allowed = self.store.get_state("spend_allowed") or {}
        today = self._today()
        if allowed.get(assistant) == today.isoformat():
            return
        spent = self.spent_today(assistant)
        decision = self.decide(assistant, "spend", "models", spent_today=spent)
        if decision["decision"] == "allow":
            return
        from assistant.services.errors import BlockedByRule, NeedsApproval

        what = f"Spend more than today's limit (${spent} so far)"
        if decision["decision"] == "block":
            self.audit(f"{assistant} assistant", what, "models", "blocked", decision["rule_id"])
            raise BlockedByRule(f"the daily spend limit was reached ({decision['rule']})", rule=decision["rule_id"])
        pending = [a for a in self.store.approvals("pending") if a["tool"] == "spend" and a["assistant"] == assistant]
        approval = pending[0] if pending else self.ask(assistant, "spend", "spend", {}, what, decision, None, "")
        raise NeedsApproval(f"over the daily spend limit: approve it first ({decision['rule']})",
                                 rule=decision["rule_id"], approval_id=approval["id"])

    def _today(self):
        return self._now().astimezone(ZoneInfo(self.settings().timezone)).date()

    def _day_start(self, days_ago: int = 0):
        from datetime import datetime, time

        zone = ZoneInfo(self.settings().timezone)
        return datetime.combine(self._today() - timedelta(days=days_ago), time(0), tzinfo=zone)

    def spent_today(self, assistant: str) -> Decimal:
        usage = self.services.store.llm.usage(since=self._day_start(), group_by="assistant")
        return sum((Decimal(g["cost_usd"]) for g in usage["groups"] if g["assistant"] == assistant), Decimal(0))

    # ---------------- approvals ----------------
    def ask(self, assistant, tool, action, args, preview, decision, conversation_id, user_text) -> dict:
        timeout = self.rules().get("approval_timeout_seconds", DEFAULT_TIMEOUT)
        now = self._now()
        approval = self.store.add_approval({
            "assistant": assistant, "tool": tool, "action": action, "args": redact(args),
            "preview": redact_text(preview),
            "asked_by_user": (user_text or "")[:500], "rule_id": decision["rule_id"], "rule_text": decision["rule"],
            "risk": RISK.get(action, "medium"), "conversation_id": conversation_id, "status": "pending",
            "result": "", "created_at": now, "expires_at": now + timedelta(seconds=timeout)})
        self.audit(f"{assistant} assistant", preview, TOOL_ACTIONS.get(tool, (action, ""))[1], "asked",
                   decision["rule_id"], approval_id=approval["id"])
        if self.services.hub is not None:
            self.services.hub.publish("approval", approval["id"], "pending", {})
        return self._approval(approval)

    def _now(self):
        clock = getattr(self.services, "clock", None)
        return clock.now() if clock is not None else utc_now()

    def _expire(self) -> None:
        now = self._now()
        for approval in self.store.approvals("pending", limit=500):
            if approval["expires_at"] <= now:
                self.store.update_approval(approval["id"], status="expired", decided_at=now,
                                           result="Not answered in time: counted as Deny. Nothing was done.")
                self.audit("you", approval["preview"], "", "expired", approval["rule_id"],
                           approval_id=approval["id"])

    def _approval(self, a: dict) -> dict:
        return {**a, "seconds_left": max(0, int((a["expires_at"] - self._now()).total_seconds()))
                if a["status"] == "pending" else 0}

    def approvals(self, status: str | None = None) -> list[dict]:
        self._expire()
        return [self._approval(a) for a in self.store.approvals(status)]

    def decide_approval(self, approval_id: str, approve: bool) -> dict:
        self._expire()
        try:
            approval = self.store.get_approval(approval_id)
        except NotFoundError:
            raise NotFound(f"no approval {approval_id}") from None
        if approval["status"] != "pending":
            raise Conflict(f"this request is already {approval['status']}", status=approval["status"])
        now = self._now()
        if not approve:
            saved = self.store.update_approval(approval_id, status="denied", decided_at=now,
                                               result="Denied by you. Nothing was done.")
            self.audit("you", approval["preview"], "", "denied", approval["rule_id"], approval_id=approval_id)
        else:
            if approval["tool"] == "spend":
                allowed = self.store.get_state("spend_allowed") or {}
                self.store.put_state("spend_allowed", {**allowed, approval["assistant"]: self._today().isoformat()})
                result = "Allowed to spend over the limit for the rest of today."
            else:
                result = self.services.assistants.run_approved(approval)
            saved = self.store.update_approval(approval_id, status="approved", decided_at=now, result=result)
            self.audit("you", approval["preview"], "", "approved", approval["rule_id"], approval_id=approval_id,
                       result=result[:300])
        if self.services.hub is not None:
            self.services.hub.publish("approval", approval_id, saved["status"], {})
        return self._approval(saved)

    # ---------------- the audit record, for the screen ----------------
    @staticmethod
    def _entry(e: dict) -> dict:
        return {k: e[k] for k in ("id", "at", "actor", "action", "target", "decision", "rule", "details")}

    def audit_page(self, q="", actor="", decision="", since=None, before_id=None, limit=100) -> dict:
        items, total = self.store.audit_page(q, actor, decision, since, before_id, min(max(limit, 1), 500))
        return {"items": [self._entry(e) for e in items], "total": total,
                "next_before_id": items[-1]["id"] if len(items) == limit else None,
                "actors": self.store.audit_actors()}

    def verify(self) -> dict:
        return self.store.audit_verify()

    # ---------------- files: counted, and refusals written down ----------------
    def file_read(self, actor: str, where: str) -> None:
        counts = self.store.get_state("file_reads") or {}
        day = self._today().isoformat()
        today = counts.get(day, {})
        today[actor] = today.get(actor, 0) + 1
        keep = sorted(counts)[-13:]
        self.store.put_state("file_reads", {**{d: counts[d] for d in keep if d != day}, day: today})

    def file_refused(self, actor: str, where: str) -> None:
        self.audit(actor, f"Read {where}", where, "blocked", "folder rule", kind="file_read",
                   reason="outside the allowed folders")

    # ---------------- alerts ----------------
    def alerts(self) -> list[dict]:
        dismissed = set(self.store.get_state("dismissed_alerts") or [])
        found = self._spend_alerts() + self._file_alerts()
        return [{**a, "dismissed": a["id"] in dismissed} for a in found]

    def dismiss_alert(self, alert_id: str) -> None:
        dismissed = list(self.store.get_state("dismissed_alerts") or [])
        if alert_id not in dismissed:
            self.store.put_state("dismissed_alerts", (dismissed + [alert_id])[-200:])

    def _spend_alerts(self) -> list[dict]:
        zone = ZoneInfo(self.settings().timezone)
        usage = self.services.store.llm.usage(since=self._day_start(7), group_by="day", timezone=zone)
        by_day = {g["day"]: Decimal(g["cost_usd"]) for g in usage["groups"]}
        today = self._today()
        spent = by_day.get(today.isoformat(), Decimal(0))
        before = [by_day.get((today - timedelta(days=i)).isoformat(), Decimal(0)) for i in range(1, 8)]
        usual = sum(before, Decimal(0)) / 7
        limits = [Decimal(r["limit_usd"]) for r in self.rules()["rules"] if r["action"] == "spend"]
        limit = min(limits) if limits else None
        alerts = []
        day = today.isoformat()
        if spent >= Decimal("0.05") and (usual == 0 or spent >= usual * 3):
            times = "far" if usual == 0 else f"{(spent / usual).quantize(Decimal('0.1'))}×"
            alerts.append({"id": f"spend:{day}", "kind": "spend", "severity": "warn",
                           "title": f"Spend is {times} higher than usual",
                           "detail": f"Today ${spent.quantize(Decimal('0.01'))}"
                                     + (f" of ${limit} limit" if limit else "")
                                     + f" · usually ${usual.quantize(Decimal('0.01'))} a day", "at": day})
        if limit and spent >= limit * Decimal("0.8"):
            alerts.append({"id": f"spend-limit:{day}", "kind": "spend", "severity": "error" if spent >= limit else "warn",
                           "title": "Daily spend limit reached" if spent >= limit else "Close to the daily spend limit",
                           "detail": f"Today ${spent.quantize(Decimal('0.01'))} of ${limit}", "at": day})
        return alerts

    def _file_alerts(self) -> list[dict]:
        counts = self.store.get_state("file_reads") or {}
        today = self._today()
        day = today.isoformat()
        alerts = []
        for actor, n in (counts.get(day) or {}).items():
            usual = sum((counts.get((today - timedelta(days=i)).isoformat()) or {}).get(actor, 0)
                        for i in range(1, 8)) / 7
            if n >= max(50, usual * 3):
                alerts.append({"id": f"files:{day}:{actor}", "kind": "files", "severity": "warn",
                               "title": "Unusual file access",
                               "detail": f"{actor.capitalize()} read {n} files today · usually {round(usual)} a day",
                               "at": day})
        refused, _ = self.store.audit_page(decision="blocked", since=self._day_start(), limit=500)
        refused = [e for e in refused if (e["details"] or {}).get("kind") == "file_read"]
        if refused:
            who = sorted({e["actor"] for e in refused})
            alerts.append({"id": f"files-outside:{day}:{len(refused)}", "kind": "files", "severity": "error",
                           "title": "Tries to read files outside the allowed folders",
                           "detail": f"{', '.join(who)} tried {len(refused)} file(s) outside the allowed folders today "
                                     f"(all blocked)", "at": day})
        return alerts

    # ---------------- hidden personal details ----------------
    def hidden_view(self) -> dict:
        items = self.store.hidden()
        conversations = {}
        for item in items:
            conversations.setdefault(item["conversation_id"], []).append(
                {k: item[k] for k in ("id", "kind", "label", "value", "unhidden", "created_at")}
                | {"may_unhide": item["kind"] in MAY_UNHIDE})
        result = []
        for conversation_id, hidden in conversations.items():
            try:
                convo = self.services.store.conversations.get(conversation_id)
                messages = self.services.store.conversations.messages(conversation_id)
            except NotFoundError:
                continue
            last = next((m for m in reversed(messages) if m["role"] == "user"), None)
            you_wrote = last["content"] if last else ""
            result.append({"conversation_id": conversation_id, "title": convo.get("title") or "",
                           "items": hidden, "you_wrote": you_wrote,
                           "model_saw": self.vault.mask(conversation_id, you_wrote, add=False)})
        return {"conversations": result}

    def set_hidden(self, item_id: str, unhidden: bool) -> dict:
        item = next((i for i in self.store.hidden() if i["id"] == item_id), None)
        if item is None:
            raise NotFound(f"no hidden item {item_id}")
        if unhidden and item["kind"] not in MAY_UNHIDE:
            raise InvalidInput(f"{item['kind'].lower()} numbers are always hidden")
        saved = self.store.set_unhidden(item_id, unhidden)
        self.audit("you", f"{'stopped hiding' if unhidden else 'hid again'} {item['label']}",
                   f"conversation {item['conversation_id']}", "done")
        return saved

    # ---------------- your data: take it with you, or erase it ----------------
    def _tables(self, session) -> list[str]:
        return [r[0] for r in session.execute(text("SELECT name FROM sqlite_master WHERE type='table' "
                                                   "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%_fts%'"))]

    def summary(self) -> dict:
        counts = {}
        with self.services.store.db.session() as session:
            for table in ("tasks", "notes", "events", "memories", "conversations", "messages", "kb_documents",
                          "meetings", "wf_runs", "audit_log"):
                counts[table] = session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
        return {"counts": counts, "confirm_word": CONFIRM_WORD}

    def export(self) -> dict:
        data = {}
        with self.services.store.db.session() as session:
            for table in self._tables(session):
                if table in NOT_EXPORTED:
                    continue
                rows = session.execute(text(f"SELECT * FROM {table}")).mappings().all()
                data[table] = [{k: (v.hex() if isinstance(v, bytes) else v) for k, v in row.items()} for row in rows]
        self.audit("you", "exported your data", f"{sum(len(v) for v in data.values())} records", "done")
        return {"format": "local-assistant-export", "version": 1, "exported_at": utc_now().isoformat(),
                "rules": self.rules(), "tables": data}

    def erase(self, confirm: str) -> dict:
        if confirm != CONFIRM_WORD:
            raise InvalidInput(f"type {CONFIRM_WORD} to confirm")
        before = self.summary()["counts"]
        db = self.services.store.db
        with db.session() as session:
            session.execute(text("PRAGMA foreign_keys=OFF"))
            for table in self._tables(session):
                if table not in KEEP_TABLES:
                    session.execute(text(f"DELETE FROM {table}"))
        fts = []
        with db.session() as session:
            fts = [r[0] for r in session.execute(text("SELECT name FROM sqlite_master WHERE type='table' "
                                                      "AND name LIKE '%_fts'"))]
            for table in fts:
                session.execute(text(f"DELETE FROM {table}"))
        removed_files = self._erase_files()
        try:
            with db.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.exec_driver_sql("VACUUM")        # the deleted rows' bytes are really gone from the file
        except Exception:                             # noqa: BLE001 - busy: the next start can vacuum
            pass
        self.audit("you", "erased all your data", "", "done", erased=before, files=removed_files)
        return {"erased": before, "files_removed": removed_files}

    def _erase_files(self) -> int:
        settings = self.settings()
        data_dir = Path(settings.data_dir)
        removed = 0
        runs_db = data_dir / "runs.db"
        if runs_db.exists():
            with sqlite3.connect(runs_db) as conn:
                for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                    conn.execute(f'DELETE FROM "{table}"')
                conn.commit()
                try:
                    conn.execute("VACUUM")
                except sqlite3.Error:
                    pass
        for folder in (settings.backups_dir, data_dir / "uploads", data_dir / "artifacts", settings.runs_dir):
            folder = Path(folder)
            if folder.is_dir():
                for child in folder.iterdir():
                    removed += 1
                    shutil.rmtree(child) if child.is_dir() else child.unlink(missing_ok=True)
        return removed

    @staticmethod
    def dumps(value) -> str:
        return json.dumps(value, ensure_ascii=False, indent=1, default=str)
