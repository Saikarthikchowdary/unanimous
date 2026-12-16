"""The morning briefing: what today holds and what happened while the user was away.

Sections (each is skipped when empty):
* today       events today in the user's time zone (repeating ones expanded), and clashes
* tasks       open tasks that are overdue, and those due today
* away        since the last briefing: reminders shown, work that keeps failing (dead jobs),
              work skipped on purpose (dropped), files that were refused
* missed      when the laptop was off for several mornings: ONE briefing covers all of them

The same function makes the waiting briefing (job briefing.daily), GET /briefing and the
streamed version (GET /briefing/stream, the WebSocket), so they always agree.
The result is cached; it is reused only while nothing it was made from has changed.
"""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from assistant import recurrence
from assistant.storage.models import Job, Notification, Task, Upload

OPEN_TASK = ("todo", "in_progress")
MAX_ITEMS = 10                                # per section; the rest is counted ("and 4 more")


def _clock(moment: datetime, zone: ZoneInfo) -> str:
    return moment.astimezone(zone).strftime("%H:%M")


def _day(moment: datetime, zone: ZoneInfo) -> str:
    local = moment.astimezone(zone)
    return f"{local:%a} {local.day} {local:%b}"


class BriefingService:
    def __init__(self, store, calendar, cache, settings_provider):
        self.store = store
        self.calendar = calendar
        self.cache = cache
        self.settings = settings_provider

    def last_briefing_time(self) -> datetime | None:
        with self.store.db.session() as session:
            return session.scalar(select(Notification.created_at).where(Notification.kind == "briefing")
                                  .order_by(Notification.id.desc()).limit(1))

    def compose(self, now: datetime, zone: str | None = None, since: datetime | None = None,
                missed: dict | None = None, day=None) -> dict:
        """now: the moment it is written. day: another date to brief on (default: today in `zone`).
        since: start of 'while you were away' (default: 24 hours before now)."""
        zone = zone or self.settings().timezone
        since = since or now - timedelta(days=1)
        key = ("briefing", now.replace(second=0, microsecond=0), zone, since, day,
               tuple(sorted((missed or {}).items())))
        fingerprint = lambda: self.store.fingerprint("events", "tasks", "jobs", "notifications", "uploads")  # noqa: E731
        result = self.cache.get_or_compute(key, fingerprint, lambda: self._compose(now, zone, since, missed, day))
        return {**result, "lines": list(result["lines"])}

    # ---------------- the work ----------------

    def _compose(self, now, zone_name, since, missed, day) -> dict:
        zone = ZoneInfo(zone_name)
        today = day or now.astimezone(zone).date()
        day_start = datetime.combine(today, time(0), zone).astimezone(UTC)
        day_end = datetime.combine(today + timedelta(days=1), time(0), zone).astimezone(UTC)
        events = self.calendar.occurrences(day_start, day_end)
        clashes = recurrence.find_clashes(events)
        overdue, due_today = self._tasks(now, day_start, day_end)
        away = self._away(since, now)

        lines = [f"Briefing for {today:%A} {today.day} {today:%B %Y} ({zone_name})."]
        if missed:
            lines.append(f"The computer was off for {missed['count']} briefings ({missed['first']} to "
                         f"{missed['last']}); this one covers all of that time.")
        if events:
            lines.append(f"Today: {len(events)} event(s).")
            for item in events[:MAX_ITEMS]:
                where = f" ({item['location']})" if item.get("location") else ""
                lines.append(f"  {_clock(item['start_at'], zone)}-{_clock(item['end_at'], zone)} "
                             f"{item['title']}{where}")
            if len(events) > MAX_ITEMS:
                lines.append(f"  and {len(events) - MAX_ITEMS} more")
            for clash in clashes[:MAX_ITEMS]:
                first, second = clash["first"], clash["second"]
                lines.append(f"  Clash: '{first['title']}' and '{second['title']}' overlap "
                             f"from {_clock(max(first['start_at'], second['start_at']), zone)}.")
        else:
            lines.append("Today: no events.")
        if overdue or due_today:
            lines.append(f"Tasks: {len(overdue)} overdue, {len(due_today)} due today.")
            for task in overdue[:MAX_ITEMS]:
                lines.append(f"  Overdue: {task['title']} (was due {_day(task['due_at'], zone)})")
            for task in due_today[:MAX_ITEMS]:
                lines.append(f"  Today: {task['title']} (by {_clock(task['due_at'], zone)})")
        else:
            lines.append("Tasks: nothing overdue or due today.")
        if any(away.values()):
            parts = [f"{len(away[name])} {label}" for name, label in (
                ("reminders", "reminder(s) shown"), ("failing", "job(s) failing"),
                ("dropped", "run(s) skipped on purpose"), ("refused", "file(s) refused")) if away[name]]
            lines.append("While you were away: " + ", ".join(parts) + ".")
            for item in away["reminders"][:MAX_ITEMS]:
                late = f" - late by {item['late_seconds'] // 60} min" if item.get("late_seconds") else ""
                lines.append(f"  Reminder: {item['title']}{late}")
            for item in away["failing"][:MAX_ITEMS]:
                lines.append(f"  Keeps failing: {item['kind']} (job {item['id']}): {item['last_error']}")
            for item in away["dropped"][:MAX_ITEMS]:
                lines.append(f"  Skipped: {item['note']}")
            for item in away["refused"][:MAX_ITEMS]:
                lines.append(f"  Refused file: {item['filename']}: {item['reason']}")

        def plain(value):
            return value.isoformat() if isinstance(value, datetime) else value

        return {
            "date": today.isoformat(), "timezone": zone_name, "written_at": now.isoformat(),
            "covers_from": since.isoformat(), "missed": missed,
            "events": [{k: plain(v) for k, v in e.items()} for e in events],
            "clashes": len(clashes),
            "tasks": {"overdue": [{"id": t["id"], "title": t["title"], "due_at": t["due_at"].isoformat()} for t in overdue],
                      "due_today": [{"id": t["id"], "title": t["title"], "due_at": t["due_at"].isoformat()} for t in due_today]},
            "away": {name: [{k: plain(v) for k, v in item.items()} for item in items] for name, items in away.items()},
            "lines": tuple(lines),
        }

    def _tasks(self, now, day_start, day_end) -> tuple[list[dict], list[dict]]:
        """Overdue = due before today began; due today = due any time today (also earlier today)."""
        with self.store.db.session() as session:
            rows = session.scalars(select(Task).where(
                Task.deleted_at.is_(None), Task.status.in_(OPEN_TASK), Task.due_at.is_not(None),
                Task.due_at < day_end).order_by(Task.due_at, Task.id)).all()
            tasks = [{"id": t.id, "title": t.title, "due_at": t.due_at} for t in rows]
        overdue = [t for t in tasks if t["due_at"] < day_start]
        due_today = [t for t in tasks if t["due_at"] >= day_start]
        return overdue, due_today

    def _away(self, since, now) -> dict:
        with self.store.db.session() as session:
            reminders = session.scalars(select(Notification).where(
                Notification.kind == "reminder", Notification.created_at >= since,
                Notification.created_at <= now).order_by(Notification.id)).all()
            failing = session.scalars(select(Job).where(
                Job.status == "dead", Job.finished_at >= since).order_by(Job.id)).all()
            dropped = session.scalars(select(Job).where(
                Job.status == "dropped", Job.finished_at >= since).order_by(Job.id)).all()
            refused = session.scalars(select(Upload).where(
                Upload.status == "rejected", Upload.updated_at >= since).order_by(Upload.created_at)).all()
            return {
                "reminders": [{"id": n.id, "title": n.title, "late_seconds": n.late_seconds or 0,
                               "due_at": n.due_at} for n in reminders],
                "failing": [{"id": j.id, "kind": j.kind, "last_error": j.last_error, "attempts": j.attempts}
                            for j in failing],
                "dropped": [{"id": j.id, "kind": j.kind, "note": j.note} for j in dropped],
                "refused": [{"id": u.id, "filename": u.filename, "reason": u.reason} for u in refused],
            }
