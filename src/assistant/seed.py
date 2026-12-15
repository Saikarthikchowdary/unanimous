"""Seed data: the fictional world of Meera Iyer, used for demos, scenarios and seed tests.

The seed folder is NOT part of the repository. Each machine points the `seed_dir` setting
at its own copy (in config.toml), so the same code works on every machine.

Two jobs:
1. check_seed()  - is the folder there, with the layout from the seed guide?
2. import_seed() - load notes, tasks, events and conversations into the database.

The importer is deliberately tolerant: the seed guide does not document field names, so it
accepts the usual spellings (title/name/subject, body/content/text, start/start_at/dtstart...).
It never guesses silently: a record it cannot understand is reported as a *problem* that names
the file, the record and the keys it found, and the record is skipped.
"""

import csv
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from assistant.recurrence import RULE_KEYS, RecurrenceError, normalise_rule, validate_event
from assistant.storage import NotFoundError, StorageError

# The seed guide's reference frame: "today is early March 2026, time zone Asia/Kolkata".
SEED_TIMEZONE = "Asia/Kolkata"
# The guide gives no exact day; dates written without a year are placed nearest to this one (gap G44).
SEED_REFERENCE_DAY = date(2026, 3, 2)
UTC = ZoneInfo("UTC")

# Key files and folders from the seed guide's folder structure. A trailing "/" means a folder.
SEED_LAYOUT = [
    "README.md",
    "documents-catalog.json",
    "feedback-samples.json",
    "brand/",
    "calendar/events.json",
    "calendar/partner-calendar-export.ics",
    "conversations/",
    "documents/",
    "files/workspace/",
    "inbox/",
    "mail/threads/",
    "meeting-transcripts/",
    "notes/notes.json",
    "phrases/time-phrases.json",
    "profile/profile.json",
    "profile/settings-profiles.json",
    "samples/text-snippets-mixed.txt",
    "tasks/tasks.json",
    "tasks/old-todo-export.csv",
]


# ======================= 1. checking the folder =======================

def check_seed(seed_dir: Path) -> dict:
    """Report whether the seed folder exists and which expected items are present."""
    seed_dir = Path(seed_dir)
    if not seed_dir.is_dir():
        return {"path": seed_dir.resolve(), "exists": False, "found": [], "missing": list(SEED_LAYOUT)}
    found, missing = [], []
    for item in SEED_LAYOUT:
        target = seed_dir / item.rstrip("/")
        ok = target.is_dir() if item.endswith("/") else target.is_file()
        (found if ok else missing).append(item)
    return {"path": seed_dir.resolve(), "exists": True, "found": found, "missing": missing}


def seed_status_line(seed_dir: Path) -> str:
    report = check_seed(seed_dir)
    if not report["exists"]:
        return f"{report['path']}  (NOT FOUND - set seed_dir in config.toml)"
    if report["missing"]:
        return f"{report['path']}  (found, but {len(report['missing'])} expected item(s) missing)"
    return f"{report['path']}  (ok, {len(report['found'])} expected items found)"


# ======================= 2. reading files tolerantly =======================

def read_json(path: Path):
    # utf-8-sig also accepts files saved with a BOM (common on Windows).
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def records_in(data, preferred_keys=()) -> list[dict]:
    """Find the list of records in a JSON document: a top-level list, or a list under a key."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in preferred_keys:
            if isinstance(data.get(key), list):
                return [item for item in data[key] if isinstance(item, dict)]
        for value in data.values():
            if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
                return value
        return [data]
    return []


def pick(record: dict, *names, default=None):
    """First non-empty value among several possible field names (case-insensitive)."""
    lowered = {str(k).lower(): v for k, v in record.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value not in (None, "", [], {}):
            return value
    return default


def stable_id(kind: str, source: str) -> str:
    """The same seed record always gets the same id, so re-importing never duplicates."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"seed:{kind}:{source}").hex


def parse_seed_time(value, timezone: str = SEED_TIMEZONE) -> datetime | None:
    """Accept ISO strings (with or without offset, 'T' or space), dates, and {"dateTime": ...} dicts.
    Times without a zone are taken to be in `timezone` (the seed's reference zone)."""
    if value in (None, ""):
        return None
    if isinstance(value, dict):                           # e.g. {"dateTime": "...", "timeZone": "..."}
        timezone = pick(value, "timeZone", "timezone", "tz", default=timezone)
        value = pick(value, "dateTime", "datetime", "date", "value")
        if value is None:
            return None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        moment = datetime.combine(value, time())
    else:
        text = str(value).strip().replace("Z", "+00:00")
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo(timezone))
    return moment


def _is_clock(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", value.strip()) is not None


def _pad_clock(value: str) -> str:
    hours, rest = value.strip().split(":", 1)
    return f"{int(hours):02d}:{rest}"


def normalise_title(title: str) -> str:
    return re.sub(r"[\W_]+", " ", title.lower()).strip()


STATUS_MAP = {
    "todo": "todo", "to do": "todo", "open": "todo", "pending": "todo", "new": "todo", "not started": "todo",
    "reopened": "todo", "backlog": "todo",
    "in_progress": "in_progress", "in progress": "in_progress", "in-progress": "in_progress", "doing": "in_progress",
    "started": "in_progress", "ongoing": "in_progress", "blocked": "in_progress", "waiting": "in_progress",
    "done": "done", "completed": "done", "complete": "done", "closed": "done", "finished": "done",
    "cancelled": "cancelled", "canceled": "cancelled", "dropped": "cancelled", "wontdo": "cancelled",
}
PRIORITY_MAP = {
    "low": "low", "p3": "low", "p4": "low", "3": "low",
    "normal": "normal", "medium": "normal", "med": "normal", "p2": "normal", "2": "normal",
    "high": "high", "p1": "high", "important": "high", "1": "high",
    "urgent": "urgent", "critical": "urgent", "p0": "urgent", "0": "urgent",
}
ROLE_MAP = {
    "user": "user", "human": "user", "meera": "user", "me": "user",
    "assistant": "assistant", "ai": "assistant", "bot": "assistant", "claude": "assistant",
    "system": "system", "tool": "tool",
}


# ======================= 3. importing into the database =======================

@dataclass
class ImportReport:
    created: dict = field(default_factory=dict)
    already_there: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)      # records skipped
    warnings: list = field(default_factory=list)      # records imported, but something was adjusted or left out

    def count(self, bucket: str, kind: str) -> None:
        target = self.created if bucket == "created" else self.already_there
        target[kind] = target.get(kind, 0) + 1


def _keys(record: dict) -> list:
    return sorted(str(k) for k in record)


def _create_once(repo, values: dict, record_id: str, report: ImportReport, kind: str):
    try:
        repo.get(record_id, include_deleted=True)
        report.count("already_there", kind)
        return False
    except NotFoundError:
        pass
    repo.create(values, actor="seed-import", record_id=record_id)
    report.count("created", kind)
    return True


def note_values(record: dict) -> dict | None:
    body = pick(record, "body", "content", "text", "note", "markdown", "description", default="")
    title = pick(record, "title", "name", "subject", "heading")
    if not title and body:
        title = str(body).strip().splitlines()[0][:80]
    if not title:
        return None
    tags = pick(record, "tags", "labels", "categories", default=[])
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    return {"title": str(title), "body": str(body), "tags": [str(t) for t in tags]}


def task_values(record: dict, timezone: str) -> tuple[dict | None, str | None]:
    title = pick(record, "title", "name", "task", "summary", "subject", "description")
    if not title:
        return None, "no title field"
    values = {"title": str(title)}
    notes = pick(record, "notes", "details", "description", "body")
    if notes and notes != title:
        values["notes"] = str(notes)
    raw_status = pick(record, "status", "state")
    if raw_status is None and isinstance(pick(record, "done", "completed"), bool):
        raw_status = "done" if pick(record, "done", "completed") else "todo"
    if raw_status is not None:
        status = STATUS_MAP.get(str(raw_status).strip().lower())
        if status is None:
            return None, f"unknown status {raw_status!r}"
        values["status"] = status
    raw_priority = pick(record, "priority", "prio", "importance")
    if raw_priority is not None:
        priority = PRIORITY_MAP.get(str(raw_priority).strip().lower())
        if priority is None:
            return None, f"unknown priority {raw_priority!r}"
        values["priority"] = priority
    raw_due = pick(record, "due_at", "due", "due_date", "deadline", "dueDate")
    if raw_due is not None:
        due = parse_seed_time(raw_due, timezone)
        if due is None:
            return None, f"unreadable due date {raw_due!r}"
        values["due_at"] = due
    return values, None


def event_values(record: dict, timezone: str, warnings: list | None = None) -> tuple[dict | None, str | None]:
    title = pick(record, "title", "summary", "name", "subject")
    if not title:
        return None, "no title field"
    zone = pick(record, "timezone", "time_zone", "tz", "timeZone", default=timezone)
    try:
        ZoneInfo(str(zone))
    except Exception:
        return None, f"unknown time zone {zone!r}"
    raw_start = pick(record, "start_at", "start", "starts_at", "start_time", "begin", "dtstart", "time")
    raw_end = pick(record, "end_at", "end", "ends_at", "end_time", "finish", "dtend")
    day = pick(record, "date", "day")
    end_was_clock = _is_clock(raw_end)
    if day:                                       # {"date": "2026-03-02", "start": "22:30", "end": "01:15"}
        raw_start = f"{day}T{_pad_clock(raw_start)}" if _is_clock(raw_start) else (raw_start or day)
        raw_end = f"{day}T{_pad_clock(raw_end)}" if end_was_clock else raw_end
    start = parse_seed_time(raw_start, str(zone))
    if start is None:
        return None, f"unreadable start {raw_start!r}"
    all_day = bool(pick(record, "all_day", "allDay", "all-day", default=False)) or (
        isinstance(raw_start, str) and len(raw_start.strip()) == 10)
    end = parse_seed_time(raw_end, str(zone))
    if end is None:
        minutes = pick(record, "duration_minutes", "duration_min", "duration", default=None)
        if all_day:
            end = start + timedelta(days=1)
        elif isinstance(minutes, (int, float)):
            end = start + timedelta(minutes=minutes)
        else:
            end = start + timedelta(hours=1)
    elif all_day and end <= start:
        end = start + timedelta(days=1)
    elif end <= start and end_was_clock:
        end = end + timedelta(days=1)             # ends after midnight, e.g. a late-night flight
    if end <= start:                              # wall clocks: the end is written before the start
        return None, f"ends before it starts ({raw_start!r} -> {raw_end!r})"
    if not _exists(start):
        # e.g. 02:30 New York on the night clocks jump 02:00 -> 03:00. Like recurrence.py, the start
        # moves forward by the jump (03:30), and the planned length is kept (gap G44).
        planned = end.replace(tzinfo=None) - start.replace(tzinfo=None)
        start = start.astimezone(UTC)
        if end.astimezone(UTC) <= start:
            end = start + planned
        if warnings is not None:
            warnings.append(f"the start {raw_start!r} does not exist in {zone} (clocks jump forward): "
                            f"moved to {start.astimezone(ZoneInfo(str(zone))):%Y-%m-%d %H:%M}, length kept")
    if end.astimezone(UTC) <= start.astimezone(UTC):
        return None, f"ends before it starts in real time ({raw_start!r} -> {raw_end!r})"
    values = {"title": str(title), "start_at": start, "end_at": end, "timezone": str(zone)}
    location = pick(record, "location", "place", "where")
    if location:
        values["location"] = str(location)
    raw_rule = pick(record, "recurrence", "rrule", "repeat", "recurring", "repeats")
    raw_rule, skipped_dates = _split_rule(raw_rule)
    if raw_rule and raw_rule is not True:
        try:
            values["recurrence"] = normalise_rule(raw_rule)
        except RecurrenceError as exc:
            return None, str(exc)
    raw_exceptions = pick(record, *EXCEPTION_KEYS)
    exceptions = {}
    for raw in (raw_exceptions, skipped_dates):
        if not raw:
            continue
        if not values.get("recurrence"):
            return None, "has exceptions but no repeat rule"
        found, problem = _seed_exceptions(raw, start, str(zone))
        if problem:
            return None, problem
        exceptions.update(found)
    if exceptions:
        values["exceptions"] = _keep_real_occurrences(values, exceptions, warnings)
    try:
        validate_event(values)
    except (RecurrenceError, ValueError) as exc:
        return None, str(exc)
    return values, None


EXCEPTION_KEYS = ("exceptions", "exdates", "exdate", "overrides", "modified_occurrences",
                  "moved_occurrences", "cancelled_dates", "skip")


def _split_rule(raw):
    """The rule and its skipped dates may arrive together:
    {"rrule": "FREQ=WEEKLY;BYDAY=MO", "exdates": [...]} or "RRULE:FREQ=...\nEXDATE:20260316T090000".
    Returns (rule, skipped dates or None)."""
    if isinstance(raw, dict):
        lowered = {str(k).lower(): v for k, v in raw.items()}
        rule = next((lowered[k] for k in RULE_KEYS if lowered.get(k)), None)
        if rule is not None:
            skipped = [lowered[k] for k in EXCEPTION_KEYS if lowered.get(k)]
            flat = [d for group in skipped for d in (group if isinstance(group, list) else [group])]
            return rule, flat or None
    if isinstance(raw, str) and "EXDATE" in raw.upper():
        rule_lines, skipped = [], []
        for line in raw.replace(";EXDATE", "\nEXDATE").splitlines():
            if line.strip().upper().startswith("EXDATE"):
                values = line.split(":", 1)[-1]
                skipped += [_ical_to_iso(v) for v in values.split(",") if v.strip()]
            elif line.strip():
                rule_lines.append(line.strip())
        return "\n".join(rule_lines), skipped or None
    return raw, None


def _ical_to_iso(value: str) -> str:
    """20260316T090000(Z) or 20260316 -> ISO text that parse_seed_time understands."""
    value = value.strip()
    found = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})(Z?))?", value)
    if not found:
        return value
    y, mo, d, h, mi, s, z = found.groups()
    return f"{y}-{mo}-{d}" if h is None else f"{y}-{mo}-{d}T{h}:{mi}:{s}{'+00:00' if z else ''}"


def _keep_real_occurrences(values: dict, exceptions: dict, warnings: list | None) -> dict:
    """An exception for a time the series never has would make the whole event unusable;
    drop just that exception and say so (gap G45)."""
    kept = {}
    for key, change in exceptions.items():
        try:
            validate_event({**values, "exceptions": {key: change}})
            kept[key] = change
        except (RecurrenceError, ValueError) as exc:
            if warnings is not None:
                warnings.append(f"exception left out: {exc}")
    return kept


def _exists(moment: datetime) -> bool:
    """False for a wall-clock time that never happens in its zone (skipped by a daylight-saving jump)."""
    if moment.tzinfo is None:
        return True
    back = moment.astimezone(UTC).astimezone(moment.tzinfo)
    return back.replace(tzinfo=None) == moment.replace(tzinfo=None)


def _occurrence_name(value, series_start: datetime, zone: str) -> str | None:
    """'2026-03-16' or '2026-03-16T10:00' (local) or an ISO time with offset -> 'YYYY-MM-DDTHH:MM'."""
    text = str(value).strip()
    if len(text) == 10:                                   # a date: the series' usual local time that day
        local_time = series_start.astimezone(ZoneInfo(zone)).strftime("%H:%M")
        text = f"{text}T{local_time}"
    moment = parse_seed_time(text, zone)
    if moment is None:
        return None
    return moment.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%dT%H:%M")


def _seed_exceptions(raw, series_start: datetime, zone: str) -> tuple[dict, str | None]:
    """Accepts: a list of dates (cancelled), a list of objects ({"date"/"original": ..., "new_start":
    ..., "new_end": ... or "cancelled": true}), or an object {original: change}."""
    items = list(raw.items()) if isinstance(raw, dict) else [(None, item) for item in
                                                             (raw if isinstance(raw, list) else [raw])]
    exceptions = {}
    for key, item in items:
        if isinstance(item, dict):
            original = key or pick(item, "original_start", "original", "occurrence", "recurrence_id",
                                   "instance", "date", "on")
            cancelled = bool(pick(item, "cancelled", "canceled", "skip", default=False)) or \
                str(pick(item, "status", default="")).lower() in {"cancelled", "canceled"}
            new_start = pick(item, "new_start", "moved_to", "start_at", "start", "new_start_at")
            new_end = pick(item, "new_end", "end_at", "end", "new_end_at")
        else:
            original, cancelled, new_start, new_end = (key or item), (key is None or item in (True, "cancelled")), None, None
        name = _occurrence_name(original, series_start, zone) if original else None
        if name is None:
            return {}, f"unreadable exception {item!r}"
        if cancelled or new_start is None:
            exceptions[name] = {"cancelled": True}
            continue
        start = parse_seed_time(new_start, zone)
        end = parse_seed_time(new_end, zone) if new_end else None
        if start is None:
            return {}, f"unreadable moved time {new_start!r}"
        if end is None:
            end = start + timedelta(hours=1)
        exceptions[name] = {"start_at": start.astimezone(ZoneInfo("UTC")).isoformat(),
                            "end_at": end.astimezone(ZoneInfo("UTC")).isoformat()}
    return exceptions, None


def conversation_parts(data, fallback_title: str) -> tuple[str, list[tuple[str, str]], str | None]:
    record = data if isinstance(data, dict) else {}
    raw_messages = data if isinstance(data, list) else pick(record, "messages", "turns", "conversation", "dialog")
    if not isinstance(raw_messages, list):
        return fallback_title, [], f"no message list (keys: {_keys(record)})"
    title = str(pick(record, "title", "topic", "subject", "name", default=fallback_title))
    messages = []
    for index, message in enumerate(raw_messages):
        if not isinstance(message, dict):
            return title, [], f"message {index} is not an object"
        raw_role = str(pick(message, "role", "speaker", "from", "author", "sender", default="user")).strip().lower()
        role = ROLE_MAP.get(raw_role, "user" if raw_role else None)
        content = pick(message, "content", "text", "message", "body", "utterance")
        if not content:
            return title, [], f"message {index} has no text (keys: {_keys(message)})"
        messages.append((role, str(content)))
    return title, messages, None


def import_seed(store, seed_dir: Path, timezone: str = SEED_TIMEZONE) -> ImportReport:
    """Load notes, tasks, events and conversations. Safe to run again: nothing is duplicated."""
    seed_dir = Path(seed_dir)
    report = ImportReport()

    def each(path: Path, preferred: tuple):
        if not path.exists():
            report.problems.append(f"{path.relative_to(seed_dir).as_posix()}: file not found")
            return []
        try:
            return records_in(read_json(path), preferred)
        except (ValueError, OSError) as exc:
            report.problems.append(f"{path.relative_to(seed_dir).as_posix()}: cannot read JSON ({exc})")
            return []

    for index, record in enumerate(each(seed_dir / "notes" / "notes.json", ("notes", "items"))):
        source = str(pick(record, "id", "note_id", default=index))
        values = note_values(record)
        if values is None:
            report.problems.append(f"notes/notes.json record {source}: no title or body (keys: {_keys(record)})")
            continue
        _safe(report, f"notes/notes.json record {source}",
              lambda: _create_once(store.notes, values, stable_id("note", source), report, "note"))

    for index, record in enumerate(each(seed_dir / "tasks" / "tasks.json", ("tasks", "items"))):
        source = str(pick(record, "id", "task_id", default=index))
        values, problem = task_values(record, timezone)
        if problem:
            report.problems.append(f"tasks/tasks.json record {source}: {problem} (keys: {_keys(record)})")
            continue
        _safe(report, f"tasks/tasks.json record {source}",
              lambda: _create_once(store.tasks, values, stable_id("task", source), report, "task"))

    for index, record in enumerate(each(seed_dir / "calendar" / "events.json", ("events", "items"))):
        source = str(pick(record, "id", "event_id", "uid", default=index))
        adjusted = []
        values, problem = event_values(record, timezone, adjusted)
        if problem:
            report.problems.append(f"calendar/events.json record {source}: {problem} (keys: {_keys(record)})")
            continue
        report.warnings += [f"calendar/events.json record {source}: {note}" for note in adjusted]
        _safe(report, f"calendar/events.json record {source}",
              lambda: _create_once(store.events, values, stable_id("event", source), report, "event"))

    for path in sorted((seed_dir / "conversations").glob("*.json")):
        try:
            data = read_json(path)
        except (ValueError, OSError) as exc:
            report.problems.append(f"conversations/{path.name}: cannot read JSON ({exc})")
            continue
        title, messages, problem = conversation_parts(data, path.stem)
        if problem:
            report.problems.append(f"conversations/{path.name}: {problem}")
            continue
        conversation_id = stable_id("conversation", path.name)

        def load_conversation():
            if _create_once(store.conversations, {"title": title}, conversation_id, report, "conversation"):
                for role, content in messages:
                    store.conversations.add_message(conversation_id, role, content)
                    report.count("created", "message")

        _safe(report, f"conversations/{path.name}", load_conversation)
    return report


DUE_FIELDS = ("due_at", "due", "due_date", "deadline", "duedate")
_NUMERIC_DAY = re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})")
_NAMED_DAY = re.compile(r"(?:(\d{1,2})[\s\-]*([a-z]{3,9})\.?|([a-z]{3,9})\.?[\s\-]*(\d{1,2}))(?:[\s,\-]+(\d{4}))?")


def day_first_order(values) -> bool:
    """Decide for a whole file whether 02/03/2026 means 2 March (day first) or February 3.
    A value with a first number above 12 proves day-first; above 12 in the second, month-first.
    With no proof either way: day-first, the usual order in India (the seed's locale)."""
    day_first_seen = month_first_seen = False
    for value in values:
        found = _NUMERIC_DAY.fullmatch(str(value).strip())
        if found:
            day_first_seen |= int(found[1]) > 12
            month_first_seen |= int(found[2]) > 12
    return not (month_first_seen and not day_first_seen)


def parse_loose_day(text: str, day_first: bool = True, reference: date = SEED_REFERENCE_DAY) -> date | None:
    """A calendar day written by hand: 27/02/2026, 15-Mar, Mar 15, 15 March 2026, 2026-02-27.
    Anything not exact ("fri", "Jul 2026", "soon") gives None: a wrong due date is worse than none."""
    text = str(text).strip().lower()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    found = _NUMERIC_DAY.fullmatch(text)
    if found:
        first, second, year = int(found[1]), int(found[2]), int(found[3])
        day, month = (first, second) if day_first else (second, first)
        try:
            return date(year, month, day)
        except ValueError:
            return None
    found = _NAMED_DAY.fullmatch(text)
    if not found:
        return None
    day, name = (found[1], found[2]) if found[1] else (found[4], found[3])
    month = _MONTHS.get(name) or _MONTHS.get(name[:3])
    if month is None:
        return None
    try:
        if found[5]:
            return date(int(found[5]), month, int(day))
        # no year: the nearest such day to the reference date
        candidates = [date(reference.year + shift, month, int(day)) for shift in (-1, 0, 1)]
    except ValueError:
        return None
    return min(candidates, key=lambda d: abs(d - reference))


_MONTHS = {name: number for number, name in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTHS.update({full: _MONTHS[full[:3]] for full in [
    "january", "february", "march", "april", "june", "july", "august", "september", "october",
    "november", "december"]})
_MONTHS["sept"] = 9


def _clean_old_due(row: dict, day_first: bool) -> str | None:
    """Rewrite the row's due date as ISO, or drop it (keeping the text in the notes).
    Returns a warning when the due date had to be left out."""
    key = next((k for k in row if k.strip().lower() in DUE_FIELDS and str(row[k]).strip()), None)
    if key is None:
        return None
    raw = str(row[key]).strip()
    if parse_seed_time(raw) is not None:
        return None
    day = parse_loose_day(raw, day_first)
    if day is not None:
        row[key] = day.isoformat()
        return None
    del row[key]
    notes_key = next((k for k in row if k.strip().lower() in ("notes", "details", "body")), "notes")
    kept = f"Old due date (not exact, left out): {raw}"
    row[notes_key] = f"{row[notes_key]}\n{kept}".strip() if row.get(notes_key) else kept
    return f"due date {raw!r} is not an exact day: task imported without one, text kept in its notes"


def import_old_todo_csv(store, csv_path: Path, timezone: str = SEED_TIMEZONE) -> ImportReport:
    """Import an export from an older to-do tool. Tasks whose title already exists are NOT
    imported again (duplicates across the two sources are reported, not doubled)."""
    report = ImportReport()
    existing = {normalise_title(t["title"]) for t in store.tasks.list_items(limit=100_000)}
    existing |= {normalise_title(t["title"]) for t in store.tasks.list_items(deleted=True, limit=100_000)}
    with open(csv_path, encoding="utf-8-sig", newline="") as file:
        rows = [{k: v for k, v in row.items() if k} for row in csv.DictReader(file)]
    day_first = day_first_order(v for row in rows for k, v in row.items() if k.strip().lower() in DUE_FIELDS)
    for index, row in enumerate(rows, start=2):                              # row 1 is the header
        warning = _clean_old_due(row, day_first)
        if warning:
            report.warnings.append(f"{Path(csv_path).name} line {index}: {warning}")
        values, problem = task_values(row, timezone)
        if problem:
            report.problems.append(f"{Path(csv_path).name} line {index}: {problem} (columns: {sorted(row)})")
            continue
        key = normalise_title(values["title"])
        if key in existing:
            report.count("already_there", "task")
            continue
        existing.add(key)
        _safe(report, f"{Path(csv_path).name} line {index}",
              lambda: _create_once(store.tasks, values, stable_id("todo-csv", key), report, "task"))
    return report


def _safe(report: ImportReport, where: str, action) -> None:
    try:
        action()
    except StorageError as exc:
        report.problems.append(f"{where}: {exc}")
