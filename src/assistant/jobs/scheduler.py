"""Scheduled work: one-off and repeating, with the M3 time rules and a rule for missed runs.

When does a schedule fire? (same rules as repeating calendar events, docs/m3-design.md)
* start_local is a wall-clock time ("2026-03-02T07:30"); a repeat rule (RRULE) repeats it on the
  wall clock of the schedule's time zone. A time skipped by a clock change moves forward by the
  gap; a time that happens twice fires once (the first).
* Fixed zone: the schedule keeps its zone ("09:00 Asia/Kolkata" for a meeting reminder).
  Floating (timezone None): it follows the `timezone` setting, so after travelling (and changing
  that setting) "7:30 briefing" means 7:30 where the user now is.
* An occurrence is known by its wall-clock name ("2026-03-06T07:30"), and a schedule remembers the
  last name it fired. So the Friday 07:30 briefing, already shown in India, is not shown AGAIN at
  07:30 in London after the user flies west: same name, already done.

Every tick (every scheduler_tick_seconds) the scheduler looks at schedules whose next run has come:
* the occurrences between the last run and now are worked out;
* an occurrence is ON TIME if it is less than ON_TIME old; older ones were MISSED (the laptop was
  shut, the app was off);
* the kind's missed rule decides: run_late (each runs, marked late), merge (one run covering all of
  them), drop (skipped and written down; an on-time one still runs);
* the jobs are added and the schedule moved on in ONE transaction, guarded by "next_run_at is still
  what I read" - so a restart, or two schedulers, can never fire the same occurrence twice.
"""

import logging
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from assistant import observability
from assistant.jobs.kinds import DROP, MERGE
from assistant.recurrence import KEY_FORMAT, RecurrenceError, build_rule, wall_to_utc

logger = logging.getLogger(__name__)

ON_TIME = timedelta(minutes=2)          # fired within 2 minutes of its time = on time
MAX_CATCH_UP = 50                       # run_late: at most this many missed runs are still done


def zone_of(schedule: dict, default_zone: str) -> str:
    return schedule.get("timezone") or default_zone


def occurrences_between(schedule: dict, zone_name: str, after: datetime | None, until: datetime,
                        limit: int = 1000, after_name: str | None = None) -> list[tuple[str, datetime]]:
    """(name, UTC time) of each occurrence in (after, until], oldest first, skipping names up to
    `after_name` (already fired). The name is the wall-clock start ("2026-03-02T07:30")."""
    zone = ZoneInfo(zone_name)
    start_wall = datetime.strptime(schedule["start_local"], KEY_FORMAT)
    if not schedule.get("rule"):
        moment = wall_to_utc(start_wall, zone)
        inside = (after is None or moment > after) and moment <= until
        fired = after_name is not None and schedule["start_local"] <= after_name
        return [(schedule["start_local"], moment)] if inside and not fired else []
    rule = build_rule(schedule["rule"], start_wall, zone)
    search_from = start_wall
    if after is not None:
        search_from = max(start_wall, after.astimezone(zone).replace(tzinfo=None) - timedelta(days=1))
    found = []
    for wall in rule.xafter(search_from, count=100_000, inc=True):
        moment = wall_to_utc(wall, zone)
        if moment > until:
            break
        name = wall.strftime(KEY_FORMAT)
        if (after is None or moment > after) and (after_name is None or name > after_name):
            found.append((name, moment))
            if len(found) >= limit:
                break
    return found


def next_occurrence(schedule: dict, zone_name: str, after: datetime,
                    after_name: str | None = None) -> tuple[str, datetime] | None:
    """The first occurrence strictly after `after` (and named after `after_name`), or None if the
    schedule has nothing left."""
    zone = ZoneInfo(zone_name)
    start_wall = datetime.strptime(schedule["start_local"], KEY_FORMAT)
    if not schedule.get("rule"):
        moment = wall_to_utc(start_wall, zone)
        fired = after_name is not None and schedule["start_local"] <= after_name
        return (schedule["start_local"], moment) if moment > after and not fired else None
    rule = build_rule(schedule["rule"], start_wall, zone)
    search_from = max(start_wall, after.astimezone(zone).replace(tzinfo=None) - timedelta(days=1))
    for wall in rule.xafter(search_from, count=100_000, inc=True):
        moment = wall_to_utc(wall, zone)
        name = wall.strftime(KEY_FORMAT)
        if moment > after and (after_name is None or name > after_name):
            return name, moment
    return None


class Scheduler:
    def __init__(self, system):
        self.system = system
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    # ---------------- one look at the schedules ----------------

    def tick(self) -> list[dict]:
        """Fire everything that has come due. Returns the jobs that were added."""
        system = self.system
        now = system.clock.now()
        default_zone = system.settings().timezone
        self._follow_the_user(now, default_zone)
        added = []
        for schedule in system.store.schedules.due(now):
            try:
                added.extend(self._fire(schedule, now, default_zone))
            except RecurrenceError as exc:                 # a broken rule: switch it off, say so
                logger.error("schedule %s has an unusable rule, disabled: %s", schedule["id"], exc)
                system.store.schedules.update(schedule["id"], {"enabled": False}, now)
                observability.record("schedule.disabled", "error", schedule_id=schedule["id"], error=str(exc))
        if added:
            system.wake_workers()
        return added

    def _follow_the_user(self, now: datetime, zone: str) -> None:
        """Floating schedules worked out in another zone (the user travelled and changed the
        timezone setting): work out their next run again, in the new zone. Runs that came due in
        the new zone while the app was off are then caught up by the missed-work rule; a run whose
        wall-clock name already fired (in the old zone) is not repeated."""
        for schedule in self.system.store.schedules.floating():
            if schedule["zone_used"] == zone or schedule["next_run_at"] is None:
                continue
            after = schedule["last_run_at"] or schedule["created_at"]
            upcoming = next_occurrence(schedule, zone, after, schedule["last_occurrence"])
            self.system.store.schedules.update(schedule["id"], {
                "next_run_at": upcoming[1] if upcoming else None, "zone_used": zone}, now)
            observability.record("schedule.rezoned", schedule_id=schedule["id"], kind=schedule["kind"],
                                 old_zone=schedule["zone_used"], new_zone=zone)

    def _fire(self, schedule: dict, now: datetime, default_zone: str) -> list[dict]:
        system = self.system
        zone = zone_of(schedule, default_zone)
        kind = system.registry.get(schedule["kind"])
        after = schedule["last_run_at"] or schedule["created_at"]
        due = occurrences_between(schedule, zone, after, now, after_name=schedule["last_occurrence"])
        upcoming = next_occurrence(schedule, zone, now, due[-1][0] if due else schedule["last_occurrence"])
        values = {"next_run_at": upcoming[1] if upcoming else None, "zone_used": zone, "last_run_at": now}
        if kind is None:
            logger.error("schedule %s has unknown kind %s; disabled", schedule["id"], schedule["kind"])
            values["enabled"] = False
            system.store.schedules.update(schedule["id"], values, now, schedule["next_run_at"])
            return []
        rule = kind.missed_rule(repeating=bool(schedule.get("rule")))
        on_time = [d for d in due if now - d[1] < ON_TIME]
        missed = [d for d in due if now - d[1] >= ON_TIME]
        max_attempts = kind.max_attempts or system.settings().job_max_attempts

        def job(name, moment, extra=None):
            late = int((now - moment).total_seconds())
            payload = {**schedule["payload"], "schedule_id": schedule["id"], "title": schedule["title"],
                       "occurrence": name, "scheduled_for": moment.isoformat(), "timezone": zone,
                       "late_seconds": late if late >= ON_TIME.total_seconds() else 0, **(extra or {})}
            return {"kind": kind.name, "payload": payload, "priority": kind.priority, "max_attempts": max_attempts,
                    "run_at": now, "dedupe_key": f"schedule:{schedule['id']}:{name}"}

        jobs, dropped = [], []
        if not due:
            pass
        elif rule == MERGE and len(due) > 1:
            first, last = due[0], due[-1]
            jobs.append(job(last[0], last[1], {"merged": {
                "count": len(due), "first": first[0], "last": last[0],
                "from": first[1].isoformat(), "to": last[1].isoformat()}}))
        elif rule == DROP:
            jobs.extend(job(name, moment) for name, moment in on_time[-1:])
            dropped = missed + on_time[:-1]
        else:                                                   # run_late, or merge of a single run
            jobs.extend(job(name, moment) for name, moment in due[-MAX_CATCH_UP:])
            dropped = due[:-MAX_CATCH_UP]

        values["last_occurrence"] = due[-1][0] if due else schedule["last_occurrence"]
        values["fired_count"] = schedule["fired_count"] + len(jobs)
        if dropped:
            note = (f"{len(dropped)} run(s) of '{schedule['title'] or kind.name}' missed while the app was off "
                    f"({dropped[0][0]} to {dropped[-1][0]}) were dropped: rule '{rule}' for {kind.name}")
            jobs.append({"kind": kind.name, "status": "dropped", "finished_at": now, "note": note,
                         "payload": {"schedule_id": schedule["id"], "occurrences": [d[0] for d in dropped]}})
        added = system.store.schedules.fire(schedule["id"], schedule["next_run_at"], values, jobs, now)
        if added is None:
            return []                                          # someone else already fired these
        queued = [j for j in added if j["status"] == "queued"]
        if missed:
            observability.record("schedule.missed", schedule_id=schedule["id"], kind=kind.name, rule=rule,
                                 missed=len(missed), queued=len(queued), dropped=len(dropped),
                                 oldest=missed[0][0])
        for item in queued:
            observability.record("job.enqueued", job_id=item["id"], kind=item["kind"], priority=item["priority"],
                                 schedule_id=schedule["id"], late_seconds=item["payload"].get("late_seconds", 0))
            system.hub.publish("job", item["id"], "queued", {"kind": item["kind"], "schedule_id": schedule["id"]})
        system.hub.publish("schedule", schedule["id"], "fired", {
            "kind": kind.name, "queued": len(queued), "missed": len(missed), "dropped": len(dropped), "rule": rule,
            "next_run_at": values["next_run_at"].isoformat() if values["next_run_at"] else None})
        return queued

    # ---------------- in the background (assistant serve) ----------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stopping.clear()
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        if self._thread is None:
            return
        self._stopping.set()
        self._thread.join(timeout)
        self._thread = None

    def _loop(self) -> None:
        while not self._stopping.is_set():
            try:
                self.tick()
            except Exception:
                logger.exception("scheduler problem; trying again next tick")
            self._stopping.wait(self.system.settings().scheduler_tick_seconds)
