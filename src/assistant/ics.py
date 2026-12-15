"""Read calendar exports (.ics, RFC 5545) from other tools - only what the assistant needs.

Supported: VEVENT with UID, SUMMARY, LOCATION, DTSTART/DTEND/DURATION (UTC "Z", TZID=Area/City,
floating times and all-day dates), RRULE, EXDATE, and RECURRENCE-ID overrides (a moved or
cancelled single occurrence). Anything else is ignored. A VEVENT that cannot be read is reported
as a problem (with its UID) instead of stopping the whole import.
"""

import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from assistant.recurrence import occurrence_key

DEFAULT_TIMEZONE = "Asia/Kolkata"

# A few Windows/Outlook time-zone names that appear in exports, mapped to IANA names.
_WINDOWS_ZONES = {
    "india standard time": "Asia/Kolkata", "utc": "UTC", "gmt standard time": "Europe/London",
    "eastern standard time": "America/New_York", "pacific standard time": "America/Los_Angeles",
    "central europe standard time": "Europe/Berlin", "w. europe standard time": "Europe/Berlin",
    "singapore standard time": "Asia/Singapore", "aus eastern standard time": "Australia/Sydney",
}
_DURATION = re.compile(r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


class IcsError(ValueError):
    pass


def _unfold(text: str) -> list[str]:
    lines = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw.strip():
            lines.append(raw)
    return lines


def _split(line: str) -> tuple[str, dict, str]:
    """'DTSTART;TZID=Asia/Kolkata:20260302T100000' -> ('DTSTART', {'TZID': 'Asia/Kolkata'}, '2026...')."""
    head, _, value = line.partition(":")
    name, *params = head.split(";")
    options = {}
    for param in params:
        key, _, val = param.partition("=")
        options[key.upper()] = val.strip('"')
    return name.upper(), options, value


def _unescape(value: str) -> str:
    return (value.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
            .replace("\\;", ";").replace("\\\\", "\\"))


def zone_for(name: str | None, default: str) -> str:
    if not name:
        return default
    try:
        ZoneInfo(name)
        return name
    except (ZoneInfoNotFoundError, ValueError):
        mapped = _WINDOWS_ZONES.get(name.strip().lower())
        if mapped:
            return mapped
        raise IcsError(f"unknown time zone {name!r}") from None


def parse_time(value: str, params: dict, default_zone: str) -> tuple[datetime, str, bool]:
    """Returns (aware moment, time zone name, all_day)."""
    value = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        day = datetime.strptime(value, "%Y%m%d")
        zone = zone_for(params.get("TZID"), default_zone)
        return day.replace(tzinfo=ZoneInfo(zone)), zone, True
    if value.endswith("Z"):
        return datetime.strptime(value[:-1], "%Y%m%dT%H%M%S").replace(tzinfo=UTC), "UTC", False
    zone = zone_for(params.get("TZID"), default_zone)
    wall = datetime.strptime(value, "%Y%m%dT%H%M%S")
    return wall.replace(tzinfo=ZoneInfo(zone)), zone, False


def parse_duration(value: str) -> timedelta:
    match = _DURATION.match(value.strip())
    if not match:
        raise IcsError(f"unreadable DURATION {value!r}")
    sign, weeks, days, hours, minutes, seconds = match.groups()
    length = timedelta(weeks=int(weeks or 0), days=int(days or 0), hours=int(hours or 0),
                       minutes=int(minutes or 0), seconds=int(seconds or 0))
    return -length if sign == "-" else length


def _blocks(lines: list[str]) -> list[list[str]]:
    blocks, current, depth = [], None, 0
    for line in lines:
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            current, depth = [], 1
        elif upper == "END:VEVENT" and current is not None:
            blocks.append(current)
            current = None
        elif current is not None:
            if upper.startswith("BEGIN:"):
                depth += 1                                # e.g. VALARM inside an event: skipped
            elif upper.startswith("END:"):
                depth -= 1
            elif depth == 1:
                current.append(line)
    return blocks


def _read_block(lines: list[str], default_zone: str) -> dict:
    data = {"exdates": []}
    for line in lines:
        name, params, value = _split(line)
        if name in ("DTSTART", "DTEND", "RECURRENCE-ID"):
            data[name] = parse_time(value, params, default_zone)
        elif name == "EXDATE":
            for part in value.split(","):
                data["exdates"].append(parse_time(part, params, default_zone))
        elif name in ("UID", "SUMMARY", "LOCATION", "RRULE", "DURATION", "STATUS"):
            data[name] = _unescape(value.strip())
    return data


def parse_ics(text: str, default_zone: str = DEFAULT_TIMEZONE) -> tuple[list[tuple[str, dict]], list[str]]:
    """Returns ([(uid, event values)], [problems])."""
    masters, overrides, problems = {}, [], []
    for number, block in enumerate(_blocks(_unfold(text)), start=1):
        uid = f"#{number}"
        try:
            data = _read_block(block, default_zone)
            uid = data.get("UID") or f"no-uid-{number}"
            if "DTSTART" not in data:
                raise IcsError("no DTSTART")
            if "RECURRENCE-ID" in data:
                overrides.append((uid, data))
                continue
            start, zone, all_day = data["DTSTART"]
            if "DTEND" in data:
                end = data["DTEND"][0]
            elif "DURATION" in data:
                end = start + parse_duration(data["DURATION"])
            else:
                end = start + (timedelta(days=1) if all_day else timedelta(hours=1))
            if end <= start:
                raise IcsError("ends before it starts")
            values = {"title": data.get("SUMMARY") or "(no title)", "start_at": start, "end_at": end,
                      "timezone": zone, "location": data.get("LOCATION", ""),
                      "recurrence": data.get("RRULE"), "exceptions": {}}
            local = ZoneInfo(zone)
            for moment, _, _ in data["exdates"]:
                key = occurrence_key(moment.astimezone(local).replace(tzinfo=None))
                values["exceptions"][key] = {"cancelled": True}
            if data.get("STATUS", "").upper() == "CANCELLED" and not values["recurrence"]:
                continue                                  # a cancelled one-off event: nothing to add
            masters[uid] = values
        except (IcsError, ValueError) as exc:
            problems.append(f"VEVENT {uid}: {exc}")

    for uid, data in overrides:
        master = masters.get(uid)
        if master is None or not master.get("recurrence"):
            problems.append(f"VEVENT {uid}: change to one occurrence, but no repeating event with that UID")
            continue
        local = ZoneInfo(master["timezone"])
        original = data["RECURRENCE-ID"][0]
        key = occurrence_key(original.astimezone(local).replace(tzinfo=None))
        if data.get("STATUS", "").upper() == "CANCELLED":
            master["exceptions"][key] = {"cancelled": True}
            continue
        start = data["DTSTART"][0]
        end = data["DTEND"][0] if "DTEND" in data else start + (master["end_at"] - master["start_at"])
        master["exceptions"][key] = {"start_at": start.astimezone(UTC).isoformat(),
                                     "end_at": end.astimezone(UTC).isoformat()}
    for values in masters.values():
        if not values["recurrence"]:
            values.pop("recurrence")
            values.pop("exceptions")
    return list(masters.items()), problems
