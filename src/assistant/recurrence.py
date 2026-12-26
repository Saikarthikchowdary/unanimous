"""Repeating events: rules, one-off exceptions, time zones and clock changes.

The rules this module follows (also in docs/m3-design.md):

1. A repeating event repeats on the WALL CLOCK of its own time zone. "Every Monday 10:00
   America/New_York" stays at 10:00 New York time after the clocks change, so its UTC time moves.
2. The rule is standard RFC 5545 RRULE text, e.g. "FREQ=WEEKLY;BYDAY=MO;COUNT=10".
3. A single occurrence is named by its ORIGINAL local start, "YYYY-MM-DDTHH:MM" (like RFC 5545's
   RECURRENCE-ID). Exceptions use that name: {"cancelled": true} or a moved start/end.
4. A local time that does not exist (the hour skipped when clocks go forward) is shifted forward
   by the gap; a local time that happens twice (clocks go back) means the FIRST one. This is what
   RFC 5545 asks for, and what Python's zoneinfo does with fold=0.
5. Each occurrence lasts as long as the original on the wall clock (a 1-hour meeting stays 1 hour).
"""

import json
import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr

MAX_OCCURRENCES = 2000                 # per event per query: protects against "every minute forever"
MAX_WINDOW = timedelta(days=366)
KEY_FORMAT = "%Y-%m-%dT%H:%M"

_DAY_NAMES = {"monday": "MO", "tuesday": "TU", "wednesday": "WE", "thursday": "TH",
              "friday": "FR", "saturday": "SA", "sunday": "SU"}


class RecurrenceError(ValueError):
    """A repeat rule or exception that cannot be used."""


# ---------- reading rules ----------

RULE_KEYS = ("rrule", "rule", "pattern")


def normalise_rule(value) -> str | None:
    """Accept RRULE text ("FREQ=WEEKLY;BYDAY=MO", with or without "RRULE:") or a simple dict /
    JSON such as {"freq": "weekly", "byday": ["MO"], "count": 5}. Returns RRULE text or None."""
    if value in (None, "", {}, []):
        return None
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("{"):
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                raise RecurrenceError(f"repeat rule is not valid JSON: {text[:60]!r}") from None
        else:
            text = text.removeprefix("RRULE:").strip()
            if "FREQ=" not in text.upper():
                simple = text.lower()
                if simple in {"daily", "weekly", "monthly", "yearly"}:
                    return f"FREQ={simple.upper()}"
                raise RecurrenceError(f"repeat rule needs FREQ=..., got {text[:60]!r}")
            return text.upper() if "UNTIL" not in text.upper() else text
    if isinstance(value, dict):
        lowered = {str(k).lower(): v for k, v in value.items()}
        inner = next((lowered[k] for k in RULE_KEYS if lowered.get(k)), None)
        if inner is not None and not (lowered.get("freq") or lowered.get("frequency")):
            extra = sorted(set(lowered) - set(RULE_KEYS))      # {"rrule": "FREQ=..."} wrapped in an object
            if extra:
                raise RecurrenceError(f"repeat rule object has more than a rule: {extra}; "
                                      "give skipped or moved dates as exceptions")
            return normalise_rule(inner)
        freq = lowered.get("freq") or lowered.get("frequency")
        if not freq:
            raise RecurrenceError(f"repeat rule has no frequency: {sorted(lowered)}")
        parts = [f"FREQ={str(freq).upper()}"]
        if lowered.get("interval"):
            parts.append(f"INTERVAL={int(lowered['interval'])}")
        days = lowered.get("byday") or lowered.get("days") or lowered.get("weekdays")
        if days:
            days = [days] if isinstance(days, str) else days
            codes = [_DAY_NAMES.get(str(d).lower(), str(d).upper()[:2]) for d in days]
            parts.append("BYDAY=" + ",".join(codes))
        if lowered.get("count"):
            parts.append(f"COUNT={int(lowered['count'])}")
        if lowered.get("until"):
            parts.append(f"UNTIL={str(lowered['until']).replace('-', '').replace(':', '')}")
        return ";".join(parts)
    raise RecurrenceError(f"repeat rule must be text or an object, got {type(value).__name__}")


def _until_to_local(rule: str, zone: ZoneInfo) -> str:
    """dateutil needs UNTIL in the same form as the start. Our start is local wall-clock time,
    so an UNTIL given in UTC ("...Z") is converted to local wall-clock time."""
    def convert(match):
        moment = datetime.strptime(match.group(1), "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
        return "UNTIL=" + moment.astimezone(zone).strftime("%Y%m%dT%H%M%S")
    return re.sub(r"UNTIL=(\d{8}T\d{6})Z", convert, rule, flags=re.IGNORECASE)


def build_rule(rule_text: str, start_local_naive: datetime, zone: ZoneInfo):
    try:
        return rrulestr(_until_to_local(rule_text, zone), dtstart=start_local_naive)
    except (ValueError, TypeError) as exc:
        raise RecurrenceError(f"repeat rule {rule_text!r} is not valid: {exc}") from None


# ---------- wall clock <-> real moments ----------

def wall_to_utc(wall: datetime, zone: ZoneInfo) -> datetime:
    """A local wall-clock time (no zone) as a real moment in UTC (rule 4 above)."""
    return wall.replace(tzinfo=zone, fold=0).astimezone(UTC)


def occurrence_key(wall: datetime) -> str:
    return wall.strftime(KEY_FORMAT)


def _parse_moment(value) -> datetime:
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    if moment.tzinfo is None:
        raise RecurrenceError("exception times must include a time zone")
    return moment.astimezone(UTC)


# ---------- checking a whole event ----------

def validate_event(event: dict) -> None:
    """Raise RecurrenceError if the rule or any exception of this event cannot be used."""
    rule_text = event.get("recurrence")
    exceptions = event.get("exceptions") or {}
    if not rule_text:
        if exceptions:
            raise RecurrenceError("only repeating events can have exceptions")
        return
    zone = ZoneInfo(event["timezone"])
    start_local = event["start_at"].astimezone(zone).replace(tzinfo=None)
    rule = build_rule(rule_text, start_local, zone)
    for key, change in exceptions.items():
        try:
            wall = datetime.strptime(key, KEY_FORMAT)
        except ValueError:
            raise RecurrenceError(f"exception {key!r}: expected the original start as YYYY-MM-DDTHH:MM") from None
        if not rule.between(wall, wall, inc=True):
            raise RecurrenceError(f"exception {key!r}: the event does not happen at that time")
        if not isinstance(change, dict):
            raise RecurrenceError(f"exception {key!r} must be an object")
        if change.get("cancelled"):
            continue
        if "start_at" not in change or "end_at" not in change:
            raise RecurrenceError(f"exception {key!r}: give start_at and end_at, or cancelled: true")
        if _parse_moment(change["end_at"]) <= _parse_moment(change["start_at"]):
            raise RecurrenceError(f"exception {key!r}: must end after it starts")


# ---------- expanding into occurrences ----------

def _occurrence(event, start_utc, end_utc, key, moved=False) -> dict:
    zone = ZoneInfo(event["timezone"])
    return {
        "event_id": event["id"], "title": event["title"], "location": event.get("location", ""),
        "start_at": start_utc, "end_at": end_utc,
        "start_local": start_utc.astimezone(zone).isoformat(), "end_local": end_utc.astimezone(zone).isoformat(),
        "timezone": event["timezone"], "recurring": bool(event.get("recurrence")),
        "occurrence": key, "moved": moved,
    }


def occurrences(event: dict, window_start: datetime, window_end: datetime) -> list[dict]:
    """Every occurrence of one event that overlaps [window_start, window_end), sorted by start."""
    if window_end <= window_start:
        raise RecurrenceError("the window must end after it starts")
    if window_end - window_start > MAX_WINDOW:
        raise RecurrenceError("ask for at most 366 days at a time")
    zone = ZoneInfo(event["timezone"])
    start_local = event["start_at"].astimezone(zone).replace(tzinfo=None)
    end_local = event["end_at"].astimezone(zone).replace(tzinfo=None)

    def overlaps(start, end):
        return start < window_end and end > window_start

    if not event.get("recurrence"):
        if overlaps(event["start_at"], event["end_at"]):
            return [_occurrence(event, event["start_at"], event["end_at"], occurrence_key(start_local))]
        return []

    rule = build_rule(event["recurrence"], start_local, zone)
    wall_length = end_local - start_local
    exceptions = event.get("exceptions") or {}
    # Search a little wider than the window, in wall-clock terms, so nothing at the edges is missed.
    search_from = (window_start - wall_length).astimezone(zone).replace(tzinfo=None) - timedelta(days=1)
    search_to = window_end.astimezone(zone).replace(tzinfo=None) + timedelta(days=1)

    found, seen = [], set()
    for wall in rule.xafter(search_from, count=MAX_OCCURRENCES, inc=True):
        if wall > search_to:
            break
        key = occurrence_key(wall)
        change = exceptions.get(key)
        seen.add(key)
        if change and change.get("cancelled"):
            continue
        if change:
            start, end = _parse_moment(change["start_at"]), _parse_moment(change["end_at"])
            moved = True
        else:
            start, end = wall_to_utc(wall, zone), wall_to_utc(wall + wall_length, zone)
            moved = False
        if overlaps(start, end):
            found.append(_occurrence(event, start, end, key, moved))
    # An occurrence moved INTO the window from outside it.
    for key, change in exceptions.items():
        if key in seen or change.get("cancelled") or "start_at" not in change:
            continue
        start, end = _parse_moment(change["start_at"]), _parse_moment(change["end_at"])
        if overlaps(start, end):
            found.append(_occurrence(event, start, end, key, moved=True))
    return sorted(found, key=lambda o: o["start_at"])


def find_clashes(items: list[dict]) -> list[dict]:
    """Pairs of occurrences whose REAL times (UTC) overlap. Two events that both say "10:00" in
    different time zones are not a clash; two that look different locally may be."""
    ordered = sorted(items, key=lambda o: o["start_at"])
    clashes = []
    for i, first in enumerate(ordered):
        for second in ordered[i + 1:]:
            if second["start_at"] >= first["end_at"]:
                break
            if first["event_id"] == second["event_id"] and first["occurrence"] == second["occurrence"]:
                continue
            overlap_start = max(first["start_at"], second["start_at"])
            overlap_end = min(first["end_at"], second["end_at"])
            clashes.append({
                "first": {k: first[k] for k in ("event_id", "title", "occurrence", "start_at", "end_at")},
                "second": {k: second[k] for k in ("event_id", "title", "occurrence", "start_at", "end_at")},
                "overlap_minutes": int((overlap_end - overlap_start).total_seconds() // 60),
            })
    return clashes


# ---------- changing a series (UI M3) ----------

def _wall(event: dict) -> tuple[datetime, datetime, ZoneInfo]:
    zone = ZoneInfo(event["timezone"])
    start = _parse_moment(event["start_at"]).astimezone(zone).replace(tzinfo=None)
    end = _parse_moment(event["end_at"]).astimezone(zone).replace(tzinfo=None)
    return start, end, zone


def carry_exceptions(exceptions: dict, old: dict, new: dict) -> tuple[dict, list[str]]:
    """Keep a series' exceptions when its time changes ("all events" at a new time).

    Exceptions are named by the original local start. If only the start time moved (same zone, same
    rule), each name moves by the same wall-clock amount: "Wed 18 Mar 15:00" becomes "Wed 18 Mar 16:00".
    A moved occurrence keeps the real time the user gave it; a cancelled one stays cancelled.
    Names the new series does not have, and all names when the zone or rule changed, are dropped.
    Returns (kept, dropped names)."""
    if not exceptions:
        return {}, []
    if old.get("timezone") != new.get("timezone") or old.get("recurrence") != new.get("recurrence") \
            or not new.get("recurrence"):
        return {}, sorted(exceptions)
    old_start, _, _ = _wall(old)
    new_start, _, zone = _wall(new)
    delta = new_start - old_start
    rule = build_rule(new["recurrence"], new_start, zone)
    kept, dropped = {}, []
    for key, change in exceptions.items():
        moved = datetime.strptime(key, KEY_FORMAT) + delta
        if rule.between(moved, moved, inc=True):
            kept[occurrence_key(moved)] = change
        else:
            dropped.append(key)
    return kept, sorted(dropped)


def _rule_parts(rule_text: str) -> list[tuple[str, str]]:
    parts = []
    for part in rule_text.split(";"):
        if "=" in part:
            name, value = part.split("=", 1)
            parts.append((name.strip().upper(), value.strip()))
    return parts


def _join(parts: list[tuple[str, str]]) -> str:
    return ";".join(f"{name}={value}" for name, value in parts)


def split_series(event: dict, occurrence: str) -> tuple[dict, dict]:
    """Cut a repeating event in two at one occurrence ("this and following").

    Returns (changes for the old series, values for the new one). The old series ends with the
    occurrence before; the new one starts at the chosen occurrence's original time, with the same
    rule (a COUNT is shared out, an UNTIL stays on the new series). Exceptions before the cut stay
    on the old series; the others move to the new one."""
    if not event.get("recurrence"):
        raise RecurrenceError("only repeating events can be split")
    start, end, zone = _wall(event)
    try:
        wall = datetime.strptime(occurrence, KEY_FORMAT)
    except ValueError:
        raise RecurrenceError(f"occurrence {occurrence!r}: expected the original start as YYYY-MM-DDTHH:MM") from None
    rule = build_rule(event["recurrence"], start, zone)
    if not rule.between(wall, wall, inc=True):
        raise RecurrenceError(f"occurrence {occurrence!r}: the event does not happen at that time")
    previous = rule.before(wall)
    if previous is None:
        raise RecurrenceError("that is the first event of the series: change all events instead")
    parts = _rule_parts(event["recurrence"])
    count = next((int(v) for k, v in parts if k == "COUNT"), None)
    old_parts = [(k, v) for k, v in parts if k not in ("COUNT", "UNTIL")]
    until = wall_to_utc(previous, zone).strftime("%Y%m%dT%H%M%SZ")
    new_parts = [(k, v) for k, v in parts if k != "COUNT"]
    if count is not None:
        done = sum(1 for _ in rule.between(start, wall, inc=True)) - 1      # occurrences before the cut
        new_parts.append(("COUNT", str(count - done)))
    exceptions = event.get("exceptions") or {}
    before = {k: v for k, v in exceptions.items() if k < occurrence}
    after = {k: v for k, v in exceptions.items() if k >= occurrence}
    old_changes = {"recurrence": _join(old_parts + [("UNTIL", until)]), "exceptions": before}
    new_values = {
        "title": event["title"], "location": event.get("location", ""), "project_id": event.get("project_id"),
        "timezone": event["timezone"], "recurrence": _join(new_parts),
        "start_at": wall_to_utc(wall, zone), "end_at": wall_to_utc(wall + (end - start), zone),
        "exceptions": after,
    }
    return old_changes, new_values
