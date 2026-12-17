"""Memories: what the assistant keeps in mind about the user, across conversations and assistants.

Categories:
  fact               something true about the user ("Omar works on project Alpha")
  preference         how the user likes things done ("prefers short answers") - every assistant sees it
  style:<assistant>  a preference for one assistant only ("style:email" - "sign off with 'Best, Omar'")
  scheduling_rule    a rule the calendar must follow ("never schedule anything on Fridays") - enforced
                     by the calendar tools themselves (assistants/rules.py); only the user sets these

M7 - every memory records WHERE it came from, HOW SURE we are and WHY:
  source             user (added or corrected by the user), conversation (learned from what the user
                     said), assistant:<name> (the user asked an assistant to remember it)
  source_ref         the conversation (and message) it came from
  source_quote       the user's own words it was taken from
  confidence         1.0 user-given or confirmed; 0.9 said directly; 0.6 inferred
  confidence_reason  that, in words

  status             active        used by the assistants (if confidence >= memory_min_confidence)
                     needs_review  two facts disagree and the rule cannot decide, or a document
                                   disagrees with a learned fact: not used until the user decides
                     superseded    replaced by a newer or user-given fact (superseded_by)
                     merged        a duplicate folded into another fact (that fact's merged_from)
                     expired       its valid_until has passed
                     stale         learned, never confirmed, older than memory_stale_days

The tidy job (memory.tidy, also part of the nightly maintenance) applies these rules; every change
it makes goes through the record history, so "why" can show it. Forgetting for good deletes the
fact and its history, removes its words from the stored model requests, and keeps only a
fingerprint so it is never learned again.
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone

from assistant import observability
from assistant.redact import redact_text
from assistant.services.errors import InvalidInput, KnowledgeUnavailable, NotFound
from assistant.services.records import RecordService, storage_errors

CATEGORY = re.compile(r"^(fact|preference|scheduling_rule|style:[a-z]{1,30})$")
STATUSES = ("active", "needs_review", "superseded", "merged", "expired", "stale")
USER_GIVEN = ("user",)
LEARNABLE = ("fact", "preference")
STATED, INFERRED, CONFIRMED = 0.9, 0.6, 1.0

LEARN_INSTRUCTIONS = """From the user's own messages (numbered), find lasting facts about the user and their
preferences that would help an assistant later (work, projects, people they work with, how they like things done).
Skip passing remarks, questions, and anything about other people only. Never record passwords, numbers of
accounts or cards, or health details. For each: content (one short sentence about the user, third person),
category ("fact" or "preference"), subject (2-4 words naming what it is about, e.g. "home city", "reply length"),
quote (the user's exact words), stated (true if the user said it directly, false if you inferred it),
valid_until (YYYY-MM-DD if the user said it stops being true then, else null).
JSON: {"facts": [{"content": "...", "category": "fact", "subject": "...", "quote": "...", "stated": true,
"valid_until": null}]}"""


def fingerprint(text: str) -> str:
    from assistant.workflows.common import normalize

    return hashlib.sha256(normalize(text).encode()).hexdigest()


def same_fact(first: str, second: str, threshold: float) -> bool:
    """Duplicates say the same thing: most words shared AND the same numbers ("team of 6" and
    "team of 9" share words but disagree - that is a conflict, not a duplicate)."""
    from assistant.workflows.common import overlap

    numbers = lambda text: set(re.findall(r"\d+(?:[.,]\d+)?", text))      # noqa: E731
    return overlap(first, second) >= threshold and numbers(first) == numbers(second)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class MemoryService(RecordService):
    kind = "memory"
    services = None                      # set by build_services (learning needs the gateway and the knowledge)
    settings = None

    # ---------------- rules for every change ----------------

    def prepare(self, values: dict, current: dict | None) -> dict:
        if "category" in values and not CATEGORY.match(str(values["category"])):
            raise InvalidInput("category: fact, preference, scheduling_rule or style:<assistant>")
        if "status" in values and values["status"] not in STATUSES:
            raise InvalidInput(f"status: one of {', '.join(STATUSES)}")
        if "confidence" in values and not 0.0 <= float(values["confidence"]) <= 1.0:
            raise InvalidInput("confidence: between 0 and 1")
        if "content" in values:
            values["content"] = redact_text(str(values["content"]).strip())   # never remember a key
            if not values["content"]:
                raise InvalidInput("content: say what to remember")
        if "subject" in values:
            values["subject"] = " ".join(str(values["subject"] or "").lower().split())[:100]
        return values

    def _now(self) -> datetime:
        clock = getattr(self.services, "clock", None)
        return clock.now() if clock else datetime.now(timezone.utc)

    def _settings(self):
        return self.settings() if self.settings else None

    def _floor(self) -> float:
        settings = self._settings()
        return settings.memory_min_confidence if settings else 0.5

    # ---------------- reading ----------------

    def known(self, status: str | None = None, limit: int = 1000) -> list[dict]:
        """Every memory not in the trash (any status), pinned first, then newest."""
        items = self.list_items(limit=limit)
        if status:
            items = [m for m in items if m["status"] == status]
        return sorted(items, key=lambda m: not m["pinned"])

    def active(self, limit: int = 1000) -> list[dict]:
        return [m for m in self.known(limit=limit) if m["status"] == "active"]

    def usable(self) -> list[dict]:
        """What the assistants are given: active, sure enough, not past its end date."""
        now = self._now()
        return [m for m in self.active() if m["confidence"] >= self._floor()
                and (m["valid_until"] is None or _aware(m["valid_until"]) > now)]

    def by_category(self, *categories: str) -> list[dict]:
        return [m for m in self.usable() if m["category"] in categories]

    # ---------------- the user's own changes ----------------

    def add_by_user(self, values: dict) -> dict:
        """The user adds a fact themselves: fully trusted. Adding it again lifts an earlier 'forget for good'."""
        self.services.store.meetings.unblock(fingerprint(values["content"]))
        return self.create({**values, "source": "user", "confidence": CONFIRMED, "status": "active",
                            "confidence_reason": "you added it yourself", "last_confirmed_at": self._now()})

    def confirm(self, memory_id: str, expected_version=None, actor: str = "user") -> dict:
        current = self.get(memory_id)
        flags = [{**f, "resolved": True} for f in current["flags"]]
        before = f" (before: {current['confidence_reason']})" if current["confidence_reason"] else ""
        return self.update(memory_id, {
            "confidence": CONFIRMED, "status": "active", "last_confirmed_at": self._now(), "flags": flags,
            "superseded_by": None, "confidence_reason": f"you confirmed it on {self._now():%d %b %Y}{before}"},
            expected_version if expected_version is not None else current["version"], actor)

    def correct(self, memory_id: str, changes: dict, expected_version, actor: str = "user") -> dict:
        allowed = {"content", "category", "subject", "valid_until", "pinned"}
        unknown = set(changes) - allowed
        if unknown:
            raise InvalidInput(f"you can change: {', '.join(sorted(allowed))}")
        values = dict(changes)
        if {"content", "category", "subject", "valid_until"} & set(changes):
            values.update({"confidence": CONFIRMED, "status": "active", "source": "user",
                           "confidence_reason": f"you corrected it on {self._now():%d %b %Y}",
                           "last_confirmed_at": self._now()})
        return self.update(memory_id, values, expected_version, actor)

    def forget(self, memory_id: str, expected_version=None, forever: bool = False, actor: str = "user") -> dict:
        """forever=False: to the trash (can be undone). forever=True: gone - the fact, its history and
        its words in stored model requests - and never learned again (only a fingerprint is kept)."""
        current = self.get(memory_id)
        version = expected_version if expected_version is not None else current["version"]
        if not forever:
            return self.delete(memory_id, version, actor)
        store = self.services.store
        self.delete(memory_id, version, actor)
        with storage_errors():
            store.memories.purge(memory_id, actor=actor)
        store.meetings.block(fingerprint(current["content"]))
        if current["subject"]:
            store.meetings.block(fingerprint("subject:" + current["subject"]))
        scrubbed = store.meetings.scrub_llm_records(current["content"])
        observability.record("memory.forgotten_for_good", memory_id=memory_id, model_requests_scrubbed=scrubbed)
        return {"id": memory_id, "forgotten": "for good", "history_removed": True,
                "model_requests_cleaned": scrubbed, "will_not_be_learned_again": True}

    def is_blocked(self, content: str, subject: str = "") -> bool:
        blocks = self.services.store.meetings
        return blocks.blocked(fingerprint(content)) or bool(subject and blocks.blocked(fingerprint("subject:" + subject)))

    # ---------------- remembering (an assistant, at the user's request) ----------------

    def remember(self, content: str, category: str, *, actor: str, conversation_id: str | None = None,
                 quote: str = "", subject: str = "") -> tuple[dict | None, str]:
        content = redact_text(content.strip())
        if self.is_blocked(content, subject):
            return None, ("You asked me to forget this for good, so I will not keep it. If you want it back, "
                          "add it yourself under memories.")
        same = self._same_as(content, category)
        if same:
            return self.update(same["id"], {"last_confirmed_at": self._now(), "status": "active",
                                            "confidence": max(same["confidence"], STATED)},
                               same["version"], actor), "Already remembered."
        saved = self.create({"content": content, "category": category, "subject": subject, "source": actor,
                             "conversation_id": conversation_id, "source_ref": conversation_id,
                             "source_quote": redact_text(quote)[:1000], "confidence": STATED,
                             "confidence_reason": "you asked me to remember it", "last_confirmed_at": self._now()},
                            actor=actor)
        return saved, f"Remembered ({category}): {content}"

    def _same_as(self, content: str, category: str) -> dict | None:
        settings = self._settings()
        threshold = settings.memory_duplicate_overlap if settings else 0.8
        for memory in self.active():
            if memory["category"] == category and (memory["content"].strip().lower() == content.strip().lower()
                                                   or same_fact(memory["content"], content, max(threshold, 0.9))):
                return memory
        return None

    # ---------------- learning from conversations (job memory.learn) ----------------

    def learning_paused(self) -> bool:
        settings = self._settings()
        return (settings is not None and not settings.memory_learning) or \
            bool(self.services.store.llm.get_state("memory_learning_paused", False))

    def set_learning(self, paused: bool) -> dict:
        self.services.store.llm.set_state("memory_learning_paused", True if paused else None)
        return self.learning_status()

    def learning_status(self) -> dict:
        settings = self._settings()
        return {"paused": self.learning_paused(),
                "paused_by_you": bool(self.services.store.llm.get_state("memory_learning_paused", False)),
                "memory_learning_setting": settings.memory_learning if settings else True}

    def queue_learning(self, conversation_id: str) -> None:
        """After a conversation turn: learn from it a little later (turns in a burst become one job)."""
        if self.learning_paused():
            return
        self.services.jobs.enqueue("memory.learn", {"conversation_id": conversation_id},
                                   run_at=self._now() + timedelta(seconds=30), dedupe_key=f"learn:{conversation_id}")

    def learn(self, conversation_id: str) -> dict:
        """Read the user's new messages in a conversation and keep the lasting facts in them, each
        with the user's words, a confidence and the reason for it."""
        from assistant.workflows.common import Deps, ask_json, contains_quote, need

        report = {"conversation_id": conversation_id, "messages_read": 0, "learned": [], "confirmed": [],
                  "skipped": []}
        if self.learning_paused():
            return {**report, "paused": True}
        store = self.services.store
        key = f"memory_learned_upto:{conversation_id}"
        upto = store.llm.get_state(key)
        messages = store.conversations.messages(conversation_id)
        ids = [m["id"] for m in messages]
        new = messages[ids.index(upto) + 1:] if upto in ids else messages
        mine = [m for m in new if m["role"] == "user"]
        report["messages_read"] = len(mine)
        if not mine:
            return report
        numbered = "\n".join(f"[{i}] {redact_text(m['content'])}" for i, m in enumerate(mine, start=1))
        deps = Deps(self.services, {"id": f"learn:{conversation_id}", "variant": {}}, self._settings())
        data = ask_json(deps, "memory_learn", LEARN_INSTRUCTIONS, numbered, lambda d: need(d, facts=list),
                        workflow="memory")
        for fact in data["facts"]:
            if not isinstance(fact, dict) or not str(fact.get("content") or "").strip():
                continue
            content, quote = str(fact["content"]).strip(), str(fact.get("quote") or "").strip()
            category = fact.get("category") if fact.get("category") in LEARNABLE else "fact"
            subject = " ".join(str(fact.get("subject") or "").lower().split())[:100]
            source = next((m for m in mine if quote and contains_quote(m["content"], quote)), None)
            if source is None:
                report["skipped"].append({"content": content, "why": "its quote is not in your messages"})
                continue
            if self.is_blocked(content, subject):
                report["skipped"].append({"content": "(something you asked me to forget)", "why": "forgotten for good"})
                continue
            stated = bool(fact.get("stated"))
            same = self._same_as(content, category)
            if same:
                self.update(same["id"], {"last_confirmed_at": self._now(),
                                         "confidence": max(same["confidence"], STATED if stated else INFERRED)},
                            same["version"], actor="memory-learning")
                report["confirmed"].append(same["id"])
                continue
            valid_until = None
            if fact.get("valid_until"):
                try:
                    valid_until = datetime.fromisoformat(str(fact["valid_until"])).replace(tzinfo=timezone.utc)
                except ValueError:
                    valid_until = None
            said_on = _aware(source["created_at"])
            saved = self.create({
                "content": content, "category": category, "subject": subject, "source": "conversation",
                "conversation_id": conversation_id, "source_ref": f"{conversation_id}/{source['id']}",
                "source_quote": redact_text(quote)[:1000], "valid_until": valid_until,
                "confidence": STATED if stated else INFERRED,
                "confidence_reason": ("you said it directly" if stated else "I inferred it from what you said")
                                     + f" on {said_on:%d %b %Y}"}, actor="memory-learning")
            report["learned"].append({"id": saved["id"], "content": content, "confidence": saved["confidence"]})
        store.llm.set_state(key, new[-1]["id"])
        observability.record("memory.learned", conversation_id=conversation_id, learned=len(report["learned"]),
                             confirmed=len(report["confirmed"]), skipped=len(report["skipped"]))
        return report

    # ---------------- tidying (job memory.tidy) ----------------

    def tidy(self) -> dict:
        from assistant.knowledge.conflicts import compare_sentences, sentences
        from assistant.workflows.common import overlap

        settings = self._settings()
        now = self._now()
        actor = "memory-tidy"
        report = {"expired": [], "stale": [], "merged": [], "superseded": [], "needs_review": [], "document_flags": [],
                  "documents_checked": False}

        def change(memory: dict, values: dict) -> dict:
            return self.update(memory["id"], values, memory["version"], actor)

        def user_given(m: dict) -> bool:
            return m["source"] in USER_GIVEN or m["confidence"] >= CONFIRMED

        # 1. out of date
        for memory in self.active():
            if memory["valid_until"] is not None and _aware(memory["valid_until"]) <= now:
                change(memory, {"status": "expired", "confidence_reason": memory["confidence_reason"]
                                + f"; expired on {_aware(memory['valid_until']):%d %b %Y} (its end date)"})
                report["expired"].append(memory["id"])
            elif not user_given(memory) and not memory["pinned"] and memory["category"] != "scheduling_rule":
                seen = _aware(memory["last_confirmed_at"] or memory["created_at"])
                if now - seen > timedelta(days=settings.memory_stale_days):
                    change(memory, {"status": "stale", "confidence_reason": memory["confidence_reason"]
                                    + f"; set aside: learned, never confirmed, not mentioned for "
                                      f"{settings.memory_stale_days}+ days"})
                    report["stale"].append(memory["id"])

        # 2. duplicates: fold into the surer (then older) one
        items = sorted(self.active(), key=lambda m: (-m["confidence"], _aware(m["created_at"])))
        gone: set[str] = set()
        for i, keeper in enumerate(items):
            if keeper["id"] in gone:
                continue
            for other in items[i + 1:]:
                if other["id"] in gone or other["category"] != keeper["category"]:
                    continue
                if same_fact(keeper["content"], other["content"], settings.memory_duplicate_overlap):
                    keeper = self.get(keeper["id"])
                    change(other, {"status": "merged", "superseded_by": keeper["id"]})
                    change(keeper, {"merged_from": [*keeper["merged_from"], {
                        "id": other["id"], "content": other["content"], "source_quote": other["source_quote"]}],
                        "last_confirmed_at": max(_aware(keeper["last_confirmed_at"] or keeper["created_at"]),
                                                 _aware(other["last_confirmed_at"] or other["created_at"]))})
                    gone.add(other["id"])
                    report["merged"].append({"kept": keeper["id"], "merged": other["id"]})

        # 3. conflicts: same subject (or the same statement with other numbers), different content
        items = [m for m in self.active() if m["category"] in LEARNABLE]
        settled: set[str] = set()
        for i, first in enumerate(items):
            for second in items[i + 1:]:
                if first["id"] in settled or second["id"] in settled:
                    continue
                same_subject = bool(first["subject"]) and first["subject"] == second["subject"] \
                    and not same_fact(first["content"], second["content"], settings.memory_duplicate_overlap)
                if not same_subject and compare_sentences(first["content"], second["content"], 0.5) is None:
                    continue
                winner, loser, why = self._settle(first, second)
                if winner is None:
                    for memory, other in ((first, second), (second, first)):
                        current = self.get(memory["id"])
                        change(current, {"status": "needs_review", "flags": [*current["flags"], {
                            "kind": "conflicting_fact", "other_id": other["id"], "other": other["content"],
                            "on": now.date().isoformat()}]})
                    report["needs_review"].append([first["id"], second["id"]])
                else:
                    loser = self.get(loser["id"])
                    change(loser, {"status": "superseded", "superseded_by": winner["id"],
                                   "confidence_reason": loser["confidence_reason"] + f"; replaced: {why}"})
                    report["superseded"].append({"kept": winner["id"], "replaced": loser["id"], "why": why})
                settled.update({first["id"], second["id"]})

        # 4. documents that say otherwise (M6 contradiction detection, on the user's indexed documents)
        knowledge = getattr(self.services, "knowledge", None)
        if knowledge is not None and knowledge.store.sources():
            try:
                for memory in [m for m in self.active() if m["category"] == "fact"]:
                    result = knowledge.search(memory["content"], k=3)
                    for passage in result["passages"] if result["enough"] else []:
                        for sentence in sentences(passage["text"]):
                            if compare_sentences(memory["content"], sentence, settings.kb_conflict_overlap) is None:
                                continue
                            where = f"{passage['workspace']}/{passage['path']}"
                            current = self.get(memory["id"])
                            if any(f.get("where") == where and f.get("quote") == sentence for f in current["flags"]):
                                continue
                            values = {"flags": [*current["flags"], {"kind": "document_disagrees", "where": where,
                                                                    "quote": sentence, "on": now.date().isoformat()}]}
                            if not user_given(current):
                                values["status"] = "needs_review"
                            change(current, values)
                            report["document_flags"].append({"memory": memory["id"], "where": where})
                report["documents_checked"] = True
            except KnowledgeUnavailable as exc:
                report["documents_skipped"] = exc.message
        observability.record("memory.tidied", **{k: len(v) for k, v in report.items() if isinstance(v, list)})
        return report

    @staticmethod
    def _settle(first: dict, second: dict) -> tuple[dict | None, dict | None, str]:
        """Which of two disagreeing facts stays: what the user gave or confirmed beats what was learned;
        otherwise the newer statement (people change their minds), if it is clearly newer; otherwise
        the user is asked (needs_review)."""
        first_user = first["source"] in USER_GIVEN or first["confidence"] >= CONFIRMED
        second_user = second["source"] in USER_GIVEN or second["confidence"] >= CONFIRMED
        if first_user != second_user:
            winner, loser = (first, second) if first_user else (second, first)
            return winner, loser, f"you told me \"{winner['content']}\" yourself"
        a, b = _aware(first["created_at"]), _aware(second["created_at"])
        if abs(a - b) >= timedelta(hours=1):
            winner, loser = (first, second) if a > b else (second, first)
            return winner, loser, f"the newer statement \"{winner['content']}\" ({max(a, b):%d %b %Y}) replaces it"
        return None, None, "they disagree and neither is newer or confirmed by you"

    # ---------------- "why do you believe this?" ----------------

    def why(self, memory_id: str) -> dict:
        try:
            memory = self.get(memory_id)
        except NotFound:
            raise NotFound(f"I hold nothing with id {memory_id} (it may have been forgotten for good)",
                           kind="memory", id=memory_id) from None
        lines = [f"I believe: \"{memory['content']}\" ({memory['category']}, confidence {memory['confidence']:.0%})."]
        source = memory["source"]
        when = f"{_aware(memory['created_at']):%d %b %Y}"
        quote = f": \"{memory['source_quote']}\"" if memory["source_quote"] else ""
        if source == "user":
            lines.append(f"Where it came from: you added or corrected it yourself ({when}).")
        elif source == "conversation":
            lines.append(f"Where it came from: something you said in a conversation on {when}{quote}.")
        elif source.startswith("assistant:"):
            lines.append(f"Where it came from: you asked the {source.split(':', 1)[1]} assistant to remember it "
                         f"on {when}{quote}.")
        else:
            lines.append(f"Where it came from: {source} ({when}){quote}.")
        if memory["confidence_reason"]:
            lines.append(f"Why this confidence: {memory['confidence_reason']}.")
        if memory["last_confirmed_at"]:
            lines.append(f"Last confirmed or repeated: {_aware(memory['last_confirmed_at']):%d %b %Y}.")
        if memory["merged_from"]:
            lines.append(f"It also stands for {len(memory['merged_from'])} similar fact(s) I had: "
                         + "; ".join(f"\"{m['content']}\"" for m in memory["merged_from"]) + ".")
        for flag in memory["flags"]:
            done = " (you have since confirmed the fact)" if flag.get("resolved") else ""
            if flag["kind"] == "document_disagrees":
                lines.append(f"Careful: {flag['where']} says \"{flag['quote']}\"{done}.")
            elif flag["kind"] == "conflicting_fact":
                lines.append(f"Careful: it disagrees with another fact, \"{flag['other']}\"{done}.")
        status = {
            "active": "I use it in every assistant." if memory["confidence"] >= self._floor()
            else "I keep it but do not use it: its confidence is below memory_min_confidence.",
            "needs_review": "I do not use it until you confirm, correct or forget it.",
            "superseded": "I no longer use it: another fact replaced it.",
            "merged": "I no longer use it on its own: it was folded into a similar fact.",
            "expired": "I no longer use it: its end date has passed.",
            "stale": "I no longer use it: it was learned, never confirmed, and not mentioned for a long time.",
        }[memory["status"]]
        lines.append(f"Status: {memory['status']}. {status}")
        if memory["superseded_by"]:
            try:
                lines.append(f"Replaced by: \"{self.get(memory['superseded_by'])['content']}\".")
            except NotFound:
                pass
        history = [{"version": h["version"], "action": h["action"], "by": h["actor"], "at": h["changed_at"],
                    "changed": h["changed_fields"]} for h in self.history(memory_id)]
        return {"id": memory_id, "answer": "\n".join(lines), "memory": memory, "history": history,
                "you_can": ["confirm it", "correct it", "forget it (to the trash)", "forget it for good"]}
