"""Reminders, the daily briefing and nightly maintenance: what the user (or the app) schedules.

Time rules (the same as repeating calendar events, M3):
* A time is kept as a WALL-CLOCK time plus a time zone ("2026-03-09T07:00" in Asia/Kolkata), and a
  repeat rule (RRULE) repeats it on that wall clock: 07:00 stays 07:00 across a clock change.
* Fixed or floating:
    - fixed (the default for reminders): the zone is stored. "Call Tokyo at 09:00 JST" stays
      09:00 in Tokyo wherever the user is.
    - floating (the default for the daily briefing): no zone is stored; it follows the `timezone`
      setting. After travelling and changing that setting, "07:30" means 07:30 where she now is.
* A time given as words ("tomorrow at 9am", "Monday") is read with the M3 phrase rules; a day
  without a time means 09:00 (a reminder at midnight is never what someone meant).
* A one-off reminder in the past is refused: it would fire at once, which is not what was asked.
"""

import uuid
from datetime import datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from assistant import observability
from assistant.jobs.scheduler import next_occurrence
from assistant.recurrence import KEY_FORMAT, RecurrenceError, build_rule, normalise_rule
from assistant.services.errors import InvalidInput, NotFound
from assistant.storage import NotFoundError
from assistant.timephrases import parse_phrase

BRIEFING_ID = "daily-briefing"
MAINTENANCE_ID = "maintenance"
MAINTENANCE_TIME = "03:30"
DAY_ONLY_TIME = time(9, 0)
KINDS = {"reminder": "reminder.fire", "briefing": "briefing.daily", "maintenance": "maintenance.daily"}


def _zone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise InvalidInput(f"unknown time zone {name!r} (a valid example: 'Europe/Berlin')") from None
    return name


def _hhmm(text: str) -> time:
    try:
        return datetime.strptime(text.strip(), "%H:%M").time()
    except (ValueError, AttributeError):
        raise InvalidInput(f"time must look like 07:30, not {text!r}") from None


class ScheduleService:
    def __init__(self, store, jobs, clock, settings_provider):
        self.store = store
        self.jobs = jobs
        self.clock = clock
        self.settings = settings_provider

    # ---------------- reading ----------------

    def describe(self, schedule: dict) -> dict:
        zone = schedule["timezone"] or self.settings().timezone
        upcoming = schedule["next_run_at"]
        return {**schedule, "floating": schedule["timezone"] is None, "zone_now": zone,
                "note": (schedule.get("payload") or {}).get("note", ""),
                "next_run_local": upcoming.astimezone(ZoneInfo(zone)).isoformat() if upcoming else None,
                "type": next((name for name, kind in KINDS.items() if kind == schedule["kind"]), schedule["kind"])}

    def get(self, schedule_id: str) -> dict:
        try:
            return self.describe(self.store.schedules.get(schedule_id))
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None

    def list_items(self, kind: str | None = None) -> list[dict]:
        return [self.describe(s) for s in self.store.schedules.list_items(kind=KINDS.get(kind, kind))]

    def delete(self, schedule_id: str) -> None:
        try:
            self.store.schedules.delete(schedule_id)
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None
        observability.record("schedule.deleted", schedule_id=schedule_id)
        self.jobs.hub.publish("schedule", schedule_id, "deleted")

    # ---------------- reminders ----------------

    def add_reminder(self, title: str, *, at: datetime | None = None, when: str | None = None,
                     repeat: str | None = None, timezone: str | None = None, floating: bool = False,
                     note: str = "") -> dict:
        title = (title or "").strip()
        if not 1 <= len(title) <= 300:
            raise InvalidInput("title must be 1-300 characters")
        if (at is None) == (when is None):
            raise InvalidInput("give either 'at' (a date and time) or 'when' (words, e.g. 'Monday at 7am')")
        if floating and timezone:
            raise InvalidInput("a floating reminder follows the timezone setting; do not give a timezone too")
        zone = _zone(timezone or self.settings().timezone)
        now = self.clock.now()
        if when is not None:
            parsed = parse_phrase(when, now, zone)
            if parsed is None:
                raise InvalidInput(f"could not understand the time {when!r}; try 'tomorrow at 9am', "
                                   f"'Monday 7:30am' or send 'at' instead")
            at = parsed["at"]
            if parsed["all_day"]:
                at = datetime.combine(at.date(), DAY_ONLY_TIME, ZoneInfo(zone))
        if at.tzinfo is None:
            raise InvalidInput("'at' must include a time zone, e.g. 2026-03-09T07:00:00+05:30")
        start_local = at.astimezone(ZoneInfo(zone)).strftime(KEY_FORMAT)
        return self._create("reminder.fire", title, start_local, None if floating else zone, zone, repeat,
                            {"note": note[:2000]}, now)

    def update_reminder(self, schedule_id: str, changes: dict) -> dict:
        """UI M4: edit a reminder. changes may hold title, note, at or when (a new time), repeat (None = no
        repeat), timezone, floating, enabled. Only what is given changes. A new time or rule counts from now:
        runs of the new time that would have been before now were never asked for, so they are not "missed"."""
        try:
            current = self.store.schedules.get(schedule_id)
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None
        if current["kind"] != KINDS["reminder"]:
            raise InvalidInput("only reminders are edited here (the briefing has PUT /briefing/schedule)")
        if "at" in changes and "when" in changes and changes["at"] is not None and changes["when"] is not None:
            raise InvalidInput("give either 'at' or 'when', not both")
        values: dict = {}
        if "title" in changes:
            title = (changes["title"] or "").strip()
            if not 1 <= len(title) <= 300:
                raise InvalidInput("title must be 1-300 characters")
            values["title"] = title
        if "note" in changes:
            values["payload"] = {**(current.get("payload") or {}), "note": (changes["note"] or "")[:2000]}
        floating = changes.get("floating", current["timezone"] is None)
        if floating and changes.get("timezone"):
            raise InvalidInput("a floating reminder follows the timezone setting; do not give a timezone too")
        zone = _zone(changes.get("timezone") or current["timezone"] or self.settings().timezone)
        stored_zone = None if floating else zone
        now = self.clock.now()
        start_local = current["start_local"]
        if changes.get("when") is not None:
            parsed = parse_phrase(changes["when"], now, zone)
            if parsed is None:
                raise InvalidInput(f"could not understand the time {changes['when']!r}; try 'tomorrow at 9am'")
            at = parsed["at"]
            if parsed["all_day"]:
                at = datetime.combine(at.date(), DAY_ONLY_TIME, ZoneInfo(zone))
            start_local = at.astimezone(ZoneInfo(zone)).strftime(KEY_FORMAT)
        elif changes.get("at") is not None:
            if changes["at"].tzinfo is None:
                raise InvalidInput("'at' must include a time zone, e.g. 2026-03-09T07:00:00+05:30")
            start_local = changes["at"].astimezone(ZoneInfo(zone)).strftime(KEY_FORMAT)
        rule = self._rule(changes["repeat"], start_local, zone) if "repeat" in changes else current["rule"]
        timing = (start_local, rule, stored_zone) != (current["start_local"], current["rule"], current["timezone"])
        enabled = changes.get("enabled", current["enabled"])
        if timing or (enabled and not current["enabled"]):
            upcoming = next_occurrence({"start_local": start_local, "rule": rule, "timezone": stored_zone}, zone, now)
            if upcoming is None:
                raise InvalidInput("that time has already passed" if not rule else
                                   "this repeat rule has no times left in the future")
            values.update({"start_local": start_local, "rule": rule, "timezone": stored_zone,
                           "next_run_at": upcoming[1], "zone_used": zone, "last_run_at": now})
        values["enabled"] = bool(enabled)
        self.store.schedules.update(schedule_id, values, now)
        observability.record("schedule.changed", schedule_id=schedule_id, fields=sorted(changes))
        self.jobs.hub.publish("schedule", schedule_id, "changed", {"kind": current["kind"]})
        return self.get(schedule_id)

    def _create(self, kind, title, start_local, stored_zone, zone, repeat, payload, now, schedule_id=None) -> dict:
        rule = self._rule(repeat, start_local, zone)
        schedule = {"start_local": start_local, "rule": rule, "timezone": stored_zone}
        upcoming = next_occurrence(schedule, zone, now)
        if upcoming is None:
            raise InvalidInput("that time has already passed" if not rule else
                               "this repeat rule has no times left in the future")
        created = self.store.schedules.create({
            "id": schedule_id or uuid.uuid4().hex, "kind": kind, "title": title, "payload": payload,
            "start_local": start_local, "timezone": stored_zone, "rule": rule, "enabled": True,
            "next_run_at": upcoming[1], "zone_used": zone, "fired_count": 0}, now)
        observability.record("schedule.created", schedule_id=created["id"], kind=kind, repeating=bool(rule),
                             floating=stored_zone is None, next_run_at=upcoming[1].isoformat())
        self.jobs.hub.publish("schedule", created["id"], "created", {"kind": kind, "title": title})
        return self.describe(created)

    @staticmethod
    def _rule(repeat, start_local, zone) -> str | None:
        if not repeat:
            return None
        try:
            rule = normalise_rule(repeat)
            build_rule(rule, datetime.strptime(start_local, KEY_FORMAT), ZoneInfo(zone))
        except RecurrenceError as exc:
            raise InvalidInput(f"repeat: {exc}") from None
        return rule

    # ---------------- the daily briefing ----------------

    def set_briefing(self, at_time: str = "07:30", timezone: str | None = None) -> dict:
        """One daily briefing. Without a timezone it is floating (follows the user when she travels)."""
        clock_time = _hhmm(at_time)
        zone = _zone(timezone or self.settings().timezone)
        now = self.clock.now()
        today = now.astimezone(ZoneInfo(zone)).date()
        start_local = datetime.combine(today, clock_time).strftime(KEY_FORMAT)
        try:
            current = self.store.schedules.get(BRIEFING_ID)
        except NotFoundError:
            return self._create("briefing.daily", "Daily briefing", start_local, timezone and zone, zone,
                                "FREQ=DAILY", {}, now, schedule_id=BRIEFING_ID)
        changed = {**current, "start_local": start_local, "timezone": timezone and zone, "rule": "FREQ=DAILY"}
        upcoming = next_occurrence(changed, zone, now)
        # last_run_at = now: runs of the NEW time that would have been before now were never
        # asked for, so they must not count as "missed" at the next run.
        self.store.schedules.update(BRIEFING_ID, {
            "start_local": start_local, "timezone": timezone and zone, "next_run_at": upcoming[1],
            "zone_used": zone, "enabled": True, "last_run_at": now}, now)
        observability.record("schedule.changed", schedule_id=BRIEFING_ID, next_run_at=upcoming[1].isoformat())
        return self.get(BRIEFING_ID)

    def ensure_maintenance(self) -> dict:
        """Nightly clean-up at 03:30 local time (floating). Created once; kept after that."""
        try:
            return self.describe(self.store.schedules.get(MAINTENANCE_ID))
        except NotFoundError:
            pass
        zone = self.settings().timezone
        now = self.clock.now()
        start = datetime.combine(now.astimezone(ZoneInfo(zone)).date(), _hhmm(MAINTENANCE_TIME))
        return self._create("maintenance.daily", "Nightly clean-up", start.strftime(KEY_FORMAT), None, zone,
                            "FREQ=DAILY", {}, now, schedule_id=MAINTENANCE_ID)

    def upcoming(self, limit: int = 10) -> list[dict]:
        return [self.describe(s) for s in self.store.schedules.list_items(enabled=True)
                if s["next_run_at"] is not None][:limit]


__all__ = ["ScheduleService", "BRIEFING_ID", "MAINTENANCE_ID"]
