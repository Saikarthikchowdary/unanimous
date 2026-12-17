"""The kinds of background work this project has, and what each one does.

| kind              | priority | if runs were missed while the app was off                         |
|-------------------|----------|-------------------------------------------------------------------|
| reminder.fire     | high     | one-off: runs late, marked late. Repeating: merged into one       |
| briefing.daily    | normal   | merged: ONE briefing covering the whole time away                 |
| hook.deliver      | normal   | (not scheduled) waiting deliveries simply run                     |
| upload.check      | normal   | (not scheduled) waiting checks simply run                         |
| import.calendar   | low      | (not scheduled) one at a time, resumes where it stopped           |
| knowledge.index   | low      | (not scheduled) one at a time, resumes after the last finished file |
| maintenance.daily | low      | dropped: cleaning up three times in a row does nothing extra      |
| workflow.run      | normal   | (not scheduled) a waiting run runs; it continues from its last step |
| memory.learn      | low      | (not scheduled) learns from a conversation's new messages only    |
| memory.tidy       | low      | dropped: only the newest clean-up matters                         |

Every handler is safe to run twice (work is done AT LEAST once, see storage/jobs.py):
a reminder looks for the notification it already made, an import skips events it already has,
an upload check looks at the upload's status first.
"""

import time
from datetime import datetime

from assistant import ics, observability
from assistant.jobs.kinds import DROP, MERGE, RUN_LATE, JobKind, PermanentJobError, Registry
from assistant.services.errors import ServiceError
from assistant.storage.jobs import PRIORITIES


HIGH, NORMAL, LOW = PRIORITIES["high"], PRIORITIES["normal"], PRIORITIES["low"]


def _late_text(seconds: int) -> str:
    if seconds < 3600:
        return f"{max(1, seconds // 60)} min"
    if seconds < 86_400:
        return f"{seconds // 3600} h {seconds % 3600 // 60} min"
    return f"{seconds // 86_400} d {seconds % 86_400 // 3600} h"


# ---------------- reminders ----------------

def fire_reminder(ctx) -> dict:
    """Show a reminder: a notification (what an open screen shows), a feed message, and the
    reminder.due hook (the user's own script can pop up a desktop notification)."""
    already = ctx.store.notifications.for_job(ctx.id, "reminder")
    if already:                                       # this job ran before and was interrupted after
        return {"notification_id": already["id"], "already_done": True}
    p = ctx.payload
    late = int(p.get("late_seconds") or 0)
    merged = p.get("merged")
    title = p.get("title") or "Reminder"
    lines = [p.get("note") or ""]
    if merged:
        lines.append(f"Missed {merged['count']} times while the computer was off "
                     f"({merged['first']} to {merged['last']}); shown once.")
    elif late:
        lines.append(f"Late by {_late_text(late)}: the computer was off at {p.get('occurrence')}.")
    scheduled_for = datetime.fromisoformat(p["scheduled_for"]) if p.get("scheduled_for") else None
    data = {"occurrence": p.get("occurrence"), "timezone": p.get("timezone"), "merged": merged,
            "scheduled_for": p.get("scheduled_for")}
    note = ctx.store.notifications.add("reminder", title, "\n".join(l for l in lines if l), data, now=ctx.now(),
                                       due_at=scheduled_for, late_seconds=late, schedule_id=p.get("schedule_id"),
                                       job_id=ctx.id)
    observability.record("reminder.fired", schedule_id=p.get("schedule_id"), job_id=ctx.id, late_seconds=late,
                         merged=merged["count"] if merged else 0)
    ctx.system.hub.publish("reminder", p.get("schedule_id"), "due", {
        "notification_id": note["id"], "title": title, "late_seconds": late, "merged": merged})
    ctx.services.hooks.notify("reminder.due", {"title": title, "notification_id": note["id"], **data,
                                               "late_seconds": late})
    return {"notification_id": note["id"], "late_seconds": late}


# ---------------- the daily briefing ----------------

def daily_briefing(ctx) -> dict:
    """Write the briefing and leave it waiting (a notification of kind 'briefing').
    A merged run (the laptop was off for days) covers everything since the last briefing."""
    already = ctx.store.notifications.for_job(ctx.id, "briefing")
    if already:
        return {"notification_id": already["id"], "already_done": True}
    p = ctx.payload
    zone = p.get("timezone") or ctx.system.settings().timezone
    now = ctx.now()
    briefing = ctx.services.briefing.compose(now, zone=zone, since=ctx.services.briefing.last_briefing_time(),
                                             missed=p.get("merged"))
    title = f"Briefing for {briefing['date']}"
    if p.get("merged"):
        title += f" (covers {p['merged']['count']} missed mornings)"
    note = ctx.store.notifications.add("briefing", title, "\n".join(briefing["lines"]), briefing, now=now,
                                       due_at=datetime.fromisoformat(p["scheduled_for"]) if p.get("scheduled_for")
                                       else now, late_seconds=int(p.get("late_seconds") or 0),
                                       schedule_id=p.get("schedule_id"), job_id=ctx.id)
    ctx.system.hub.publish("briefing", note["id"], "ready", {"title": title, "date": briefing["date"]})
    ctx.services.hooks.notify("briefing.ready", {"notification_id": note["id"], "title": title,
                                                 "date": briefing["date"]})
    return {"notification_id": note["id"], "lines": len(briefing["lines"])}


# ---------------- telling the user's scripts (hooks) ----------------

def deliver_hook(ctx) -> dict:
    p = ctx.payload
    hooks = ctx.services.hooks
    if hooks.find(p.get("hook")) is None:
        hooks.log.finish(p["delivery_id"], "failed", None, "this hook was removed from config.toml")
        raise PermanentJobError(f"hook '{p.get('hook')}' is no longer configured")
    ok, exit_code, error = hooks.run_delivery(p["hook"], p["delivery_id"], final=ctx.last_attempt)
    if not ok:
        raise RuntimeError(error or f"exit code {exit_code}")
    return {"exit_code": exit_code}


# ---------------- importing a calendar file (long, cancellable, resumable) ----------------

def import_calendar(ctx) -> dict:
    """Import a .ics file from a workspace, one event at a time.

    * Between events it checks "was I cancelled?"; when cancelled it stops and reports how far it
      got. Events already imported stay (each one is complete); nothing is half-written.
    * After each event it saves a checkpoint, so a job interrupted by a restart - or cancelled and
      then retried - continues where it stopped instead of starting again.
    * Running the same file again never makes duplicates: each event's UID gives a stable id."""
    p = ctx.payload
    services = ctx.services
    try:
        target = services.boundary.resolve(p["workspace"], p["path"])
    except ServiceError as exc:
        raise PermanentJobError(exc.message) from None
    try:
        text = target.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise PermanentJobError(f"cannot read {p['path']}: {exc}") from None
    try:
        events, problems = ics.parse_ics(text, ctx.system.settings().timezone)
    except ics.IcsError as exc:
        raise PermanentJobError(f"{p['path']} is not a usable calendar file: {exc}") from None
    total = len(events)
    start = int(ctx.checkpoint.get("next", 0))
    report = ctx.checkpoint.get("report") or {"created": 0, "already_there": 0, "problems": list(problems)}
    pace = min(1.0, max(0.0, float(p.get("pace_ms", 0)) / 1000))     # slows it down for demonstrations
    if start:
        observability.record("import.resumed", job_id=ctx.id, at_event=start, total=total)
    ctx.progress(start, total, f"importing {p['path']}", force=True)
    for index in range(start, total):
        ctx.stop_if_cancelled({**report, "done": index, "total": total,
                               "message": f"stopped after {index} of {total} events; "
                                          f"retry this job to import the rest"})
        uid, values = events[index]
        services.calendar.import_ics_event(uid, values, report, actor="import")
        ctx.save_checkpoint({"next": index + 1, "report": report})
        ctx.progress(index + 1, total, f"importing {p['path']}")
        if pace:
            time.sleep(pace)
    return {**report, "done": total, "total": total}


# ---------------- indexing documents (M6: long, cancellable, resumable) ----------------

def index_documents(ctx) -> dict:
    """Index one knowledge source. Safe to run again: unchanged files are skipped, each document is
    saved in one transaction, and the checkpoint lists the files already done (knowledge/indexer.py)."""
    from assistant.services.errors import KnowledgeUnavailable, NotFound

    try:
        return ctx.services.knowledge.run_index(ctx)
    except (KnowledgeUnavailable, NotFound) as exc:
        raise PermanentJobError(exc.message) from None


# ---------------- checking an upload ----------------

def check_upload(ctx) -> dict:
    return ctx.services.uploads.check(ctx.payload["upload_id"], ctx)


# ---------------- nightly maintenance ----------------

def maintenance(ctx) -> dict:
    from assistant.storage import retention

    settings = ctx.system.settings()
    now = ctx.now()
    counts = retention.apply(ctx.store, now, settings.retention_days, settings.trash_days,
                             runs_dir=settings.runs_dir)
    counts["uploads_expired"] = ctx.services.uploads.expire(now)
    try:                                               # M7: the long-term memory is tidied every night too
        tidy = ctx.services.memories.tidy()
        counts["memory"] = {k: len(v) for k, v in tidy.items() if isinstance(v, list)}
    except Exception as exc:                           # noqa: BLE001 - retention must not fail because of it
        counts["memory"] = f"not tidied: {exc}"
    return counts


# ---------------- M7: multi-step runs and long-term memory ----------------

def run_workflow(ctx) -> dict:
    """One run of a multi-step assistant (meeting, presentation, email): see workflows/runtime.py."""
    return ctx.services.runs.execute(ctx)


def _memory_job(ctx, work):
    from assistant.workflows.common import StepError

    try:
        return work()
    except StepError as exc:
        if exc.temporary:
            raise RuntimeError(exc.message) from None          # tried again later
        raise PermanentJobError(exc.message) from None


def learn_memory(ctx) -> dict:
    return _memory_job(ctx, lambda: ctx.services.memories.learn(ctx.payload["conversation_id"]))


def tidy_memory(ctx) -> dict:
    return _memory_job(ctx, ctx.services.memories.tidy)


def build_registry() -> Registry:
    return Registry([
        JobKind("reminder.fire", fire_reminder, "show a reminder and tell hooks (reminder.due)",
                priority=HIGH, max_attempts=3, missed=RUN_LATE, missed_repeating=MERGE,
                why="a one-off reminder still matters late (it says how late); a repeating one missed "
                    "5 times is shown once, saying how often it was missed"),
        JobKind("briefing.daily", daily_briefing, "write the morning briefing and leave it waiting",
                priority=NORMAL, max_attempts=3, missed=MERGE,
                why="three old briefings are noise; one briefing covering the whole time away is useful"),
        JobKind("hook.deliver", deliver_hook, "run a local script configured in config.toml",
                priority=NORMAL, concurrency=2, missed=RUN_LATE,
                why="never scheduled; a waiting delivery is still delivered"),
        JobKind("upload.check", check_upload, "check an uploaded file and put it into its workspace",
                priority=NORMAL, max_attempts=3, concurrency=2, missed=RUN_LATE,
                why="never scheduled; a waiting check still runs"),
        JobKind("import.calendar", import_calendar, "import a .ics file (cancellable, resumes after a stop)",
                priority=LOW, max_attempts=3, concurrency=1, missed=RUN_LATE,
                why="never scheduled; one import at a time so the user's own work comes first"),
        JobKind("knowledge.index", index_documents, "index a document folder (only what changed; resumes)",
                priority=LOW, max_attempts=3, concurrency=1, missed=RUN_LATE,
                why="never scheduled; one indexing run at a time so the user's own work comes first"),
        JobKind("workflow.run", run_workflow, "run a multi-step assistant (meeting, presentation, email)",
                priority=NORMAL, max_attempts=4, concurrency=2, missed=RUN_LATE,
                why="never scheduled; a waiting or interrupted run still runs and continues from its last step"),
        JobKind("memory.learn", learn_memory, "learn lasting facts about the user from a conversation",
                priority=LOW, max_attempts=3, concurrency=1, missed=RUN_LATE,
                why="never scheduled; it reads only the messages it has not read yet"),
        JobKind("memory.tidy", tidy_memory, "merge, expire and settle remembered facts; flag what documents contradict",
                priority=LOW, max_attempts=2, concurrency=1, missed=DROP,
                why="only the newest clean-up matters; missed ones are written down as dropped"),
        JobKind("maintenance.daily", maintenance, "apply the retention rules, remove expired uploads",
                priority=LOW, max_attempts=2, concurrency=1, missed=DROP,
                why="only the newest clean-up matters; missed ones are written down as dropped"),
    ])


def dead_job_listener(services):
    """A job that keeps failing must not fail silently: it becomes a notification (the open screen
    shows it) and a job.dead hook event. A dead hook delivery does not fire job.dead again, or a
    broken script would keep triggering itself."""

    def on_dead(job: dict) -> None:
        body = (f"{job.get('note') or 'it stopped'}. Last error: {job.get('last_error') or 'unknown'}. "
                f"Fix the cause, then retry it: POST /api/v2/jobs/{job['id']}/retry")
        note = services.store.notifications.add(
            "job_dead", f"Background work keeps failing: {job['kind']}", body,
            {"job_id": job["id"], "kind": job["kind"], "attempts": job["attempts"], "last_error": job.get("last_error")},
            now=services.clock.now(), job_id=job["id"])
        services.hub.publish("notification", note["id"], "job_dead", {"job_id": job["id"], "kind": job["kind"]})
        if job["kind"] != "hook.deliver":
            services.hooks.notify("job.dead", {"job_id": job["id"], "kind": job["kind"],
                                               "attempts": job["attempts"], "last_error": job.get("last_error")})

    return on_dead
