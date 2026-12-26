"""Calendar: events, repeating events with one-off exceptions, clashes, and importing .ics files.

Rules (time-zone rules are in assistant/recurrence.py):
* A repeat rule is checked before it is saved; so is every exception.
* Changing only a series' start time keeps its exceptions: their names move with the time (UI M3,
  "all events", see recurrence.carry_exceptions). Changing its time zone or rule clears them (they
  named occurrences of the old series), unless the same request sends new exceptions.
* "This and following" splits a series in two in one transaction (split_series).
* A clash is two occurrences whose real (UTC) times overlap. It is a HINT returned with the
  saved event - the assistant does not refuse double-booking, people do it on purpose.
* Importing the same .ics twice creates nothing new: each event's UID gives it a stable id.
"""

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from assistant import ics, recurrence
from assistant.recurrence import RecurrenceError
from assistant.services.errors import Conflict, InvalidInput, NotFound
from assistant.services.records import RecordService, storage_errors
from assistant.storage import NotFoundError

CLASH_LOOKAHEAD = timedelta(days=90)
SERIES_FIELDS = {"start_at", "timezone", "recurrence"}


def _moment(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            raise InvalidInput(f"not a date/time: {value!r}") from None
    if value is None or value.tzinfo is None:
        raise InvalidInput("times must include a time zone, e.g. 2026-03-09T10:00:00+05:30")
    return value


class CalendarService(RecordService):
    kind = "event"
    cache = None                 # M4: a ResultCache, set by build_services

    # ---------- checks before every write ----------

    def prepare(self, values: dict, current: dict | None) -> dict:
        if "recurrence" in values:
            try:
                values["recurrence"] = recurrence.normalise_rule(values["recurrence"])
            except RecurrenceError as exc:
                raise InvalidInput(str(exc)) from None
        if current is not None and SERIES_FIELDS & set(values) and "exceptions" not in values:
            if current.get("exceptions") and any(values[f] != current.get(f) for f in SERIES_FIELDS & set(values)):
                try:
                    values["exceptions"], _ = recurrence.carry_exceptions(
                        current["exceptions"], current, {**current, **values})
                except (RecurrenceError, ValueError, KeyError, TypeError):
                    values["exceptions"] = {}               # the new values are checked (and refused) below
        merged = {**(current or {}), **values}
        if "start_at" not in merged or "end_at" not in merged:
            return values                                     # the repository reports what is missing
        merged["start_at"], merged["end_at"] = _moment(merged["start_at"]), _moment(merged["end_at"])
        merged.setdefault("timezone", "UTC")
        try:
            ZoneInfo(merged["timezone"])
            recurrence.validate_event(merged)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise InvalidInput(str(exc) if isinstance(exc, RecurrenceError) else
                               f"unknown time zone {merged['timezone']!r}") from None
        return values

    def change_event(self, before: dict, after: dict) -> str:
        changed = {k for k in after if k not in ("version", "updated_at") and after[k] != before.get(k)}
        return "event.occurrence_changed" if changed == {"exceptions"} else "event.updated"

    # ---------- reading the calendar ----------

    def _all_events(self) -> list[dict]:
        with storage_errors():
            return self.repo.list_items(limit=100_000)

    def occurrences(self, start: datetime, end: datetime, event_id: str | None = None) -> list[dict]:
        start, end = _moment(start).astimezone(UTC), _moment(end).astimezone(UTC)

        def work_out():
            events = [self.get(event_id)] if event_id else self._all_events()
            found = []
            try:
                for event in events:
                    found.extend(recurrence.occurrences(event, start, end))
            except RecurrenceError as exc:
                raise InvalidInput(str(exc)) from None
            return sorted(found, key=lambda o: o["start_at"])

        if self.cache is None:
            return work_out()
        # M4: expanding every repeating event is the slow part of reading the calendar. The answer is
        # reused only while the events table is exactly as it was (see assistant/cache.py).
        found = self.cache.get_or_compute(("occurrences", start, end, event_id),
                                          lambda: self.store.fingerprint("events"), work_out)
        return [dict(o) for o in found]

    def clashes(self, start: datetime, end: datetime) -> list[dict]:
        return recurrence.find_clashes(self.occurrences(start, end))

    def clashes_for(self, event: dict) -> list[dict]:
        """Clash hints for one event: its occurrences in the next 90 days against everything else."""
        start = event["start_at"]
        end = start + CLASH_LOOKAHEAD if event.get("recurrence") else event["end_at"]
        return [c for c in self.clashes(start, end)
                if event["id"] in (c["first"]["event_id"], c["second"]["event_id"])]

    # ---------- one occurrence of a repeating event ----------

    def _set_exception(self, event_id, occurrence, change, expected_version, actor):
        event = self.get(event_id)
        exceptions = dict(event.get("exceptions") or {})
        if change is None:
            if occurrence not in exceptions:
                raise NotFound(f"occurrence {occurrence!r} of event '{event_id}' has no change to undo")
            exceptions.pop(occurrence)
        else:
            exceptions[occurrence] = change
        return self.update(event_id, {"exceptions": exceptions}, expected_version, actor)

    def move_occurrence(self, event_id: str, occurrence: str, start_at, end_at, expected_version,
                        actor: str = "user") -> dict:
        change = {"start_at": _moment(start_at).astimezone(UTC).isoformat(),
                  "end_at": _moment(end_at).astimezone(UTC).isoformat()}
        return self._set_exception(event_id, occurrence, change, expected_version, actor)

    def cancel_occurrence(self, event_id: str, occurrence: str, expected_version, actor: str = "user") -> dict:
        return self._set_exception(event_id, occurrence, {"cancelled": True}, expected_version, actor)

    def restore_occurrence(self, event_id: str, occurrence: str, expected_version, actor: str = "user") -> dict:
        return self._set_exception(event_id, occurrence, None, expected_version, actor)

    # ---------- "this and following" ----------

    def split_series(self, event_id: str, occurrence: str, changes: dict, expected_version,
                     actor: str = "user") -> dict:
        """End the series before `occurrence` and start a new one there with `changes`, in one
        transaction. Safe to repeat: the new series' id comes from (event, occurrence, version), so a
        retry after success finds it instead of splitting twice.
        Returns {"previous": old series (now ending earlier), "series": new series, "dropped_exceptions"}."""
        version = self._require_version(expected_version, event_id)
        event = self.get(event_id)
        seen = version if version is not None else event["version"]
        new_id = uuid.uuid5(uuid.NAMESPACE_URL, f"split:{event_id}:{occurrence}:{seen}").hex
        if event["version"] != seen:
            try:
                return {"previous": event, "series": self.repo.get(new_id), "dropped_exceptions": [],
                        "replayed": True}
            except NotFoundError:
                raise Conflict(f"event '{event_id}' changed since you read it (now version {event['version']})",
                               fields=[], current_version=event["version"]) from None
        try:
            old_changes, new_values = recurrence.split_series(event, occurrence)
        except RecurrenceError as exc:
            raise InvalidInput(str(exc)) from None
        changes = {k: v for k, v in changes.items() if k != "exceptions"}
        target = {**new_values, **changes}
        dropped = []
        if SERIES_FIELDS & set(changes):
            target["exceptions"], dropped = recurrence.carry_exceptions(new_values["exceptions"], new_values, target)
        target = self.prepare(target, None)
        old_changes = self.prepare(old_changes, event)
        with storage_errors():
            previous, series = self.repo.update_and_create(event_id, old_changes, seen, target, new_id, actor)
        self.emit("event.updated", previous)
        self.emit("event.created", series)
        return {"previous": previous, "series": series, "dropped_exceptions": dropped, "replayed": False}

    # ---------- importing another calendar tool's export ----------

    def import_ics(self, text: str, actor: str = "import") -> dict:
        events, problems = ics.parse_ics(text)
        report = {"created": 0, "already_there": 0, "problems": problems}
        for uid, values in events:
            self.import_ics_event(uid, values, report, actor)
        return report

    def import_ics_event(self, uid: str, values: dict, report: dict, actor: str = "import") -> None:
        """Import one parsed VEVENT into `report` (created / already_there / problems). Safe to repeat:
        the UID gives a stable id. Long imports (M4 job) call this one event at a time, so they can
        stop between events and resume where they were."""
        record_id = uuid.uuid5(uuid.NAMESPACE_URL, f"ics:{uid}").hex
        try:
            self.repo.get(record_id, include_deleted=True)
            report["already_there"] += 1
            return
        except NotFoundError:
            pass                                              # new: create it below
        try:
            self.create(values, actor=actor, record_id=record_id)
            report["created"] += 1
        except InvalidInput as exc:
            report["problems"].append(f"event {uid}: {exc.message}")
