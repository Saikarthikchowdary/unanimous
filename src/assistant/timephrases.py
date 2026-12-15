"""Turn everyday date phrases into real times: "tomorrow at 3pm", "next Friday", "in 2 hours".

Rule: understood -> an exact answer; not understood -> None. It never guesses. A wrong time is
worse than "please say it another way", so anything ambiguous or unusual returns None, and from
M5 the language model handles the rest (and can be checked against this for the simple cases).

Supported (case-insensitive):
  today / tomorrow / yesterday / tonight / day after tomorrow
  monday..sunday, "this friday", "next friday" (= the friday of next week)
  "in 3 days" / "in 2 weeks" / "in 90 minutes" / "in 1 hour"
  "2026-03-12", "12 March", "March 12", "12 Mar 2026"   (no year: the nearest such date)
  times: "at 3pm", "3:30 pm", "15:00", "noon", "midnight", "morning" (09:00), "evening" (18:00)
A day without a time means the start of that day (00:00) and is flagged all_day.
"""

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
MONTHS.update({name[:3]: number for name, number in list(MONTHS.items())})
MONTHS["sept"] = 9
NAMED_TIMES = {"noon": time(12), "midday": time(12), "midnight": time(0), "morning": time(9),
               "afternoon": time(15), "evening": time(18), "tonight": time(20)}
UNITS = {"minute": "minutes", "minutes": "minutes", "min": "minutes", "mins": "minutes",
         "hour": "hours", "hours": "hours", "hr": "hours", "hrs": "hours",
         "day": "days", "days": "days", "week": "weeks", "weeks": "weeks"}


def _take_time(text: str) -> tuple[str, time | None, bool]:
    """Find a clock time in the text. Returns (text without it, time, found_but_invalid)."""
    match = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b", text)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2) or 0)
        if not 1 <= hour <= 12 or minute > 59:
            return text, None, True
        hour = hour % 12 + (12 if match.group(3).startswith("p") else 0)
        return text.replace(match.group(0), " "), time(hour, minute), False
    match = re.search(r"\b(?:at\s+)?([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if match:
        return text.replace(match.group(0), " "), time(int(match.group(1)), int(match.group(2))), False
    for word, value in NAMED_TIMES.items():
        match = re.search(rf"\b(?:at\s+|in\s+the\s+|this\s+)?{word}\b", text)
        if match:
            return text.replace(match.group(0), " "), value, False
    return text, None, False


def _take_day(text: str, today) -> tuple[str, object | None]:
    words = text.split()
    joined = " ".join(words)
    simple = {"today": 0, "tomorrow": 1, "yesterday": -1, "day after tomorrow": 2}
    for phrase in sorted(simple, key=len, reverse=True):
        if re.search(rf"\b{phrase}\b", joined):
            return joined.replace(phrase, " "), today + timedelta(days=simple[phrase])
    match = re.search(r"\b(this|next|coming)?\s*(" + "|".join(WEEKDAYS) + r")\b", joined)
    if match:
        target = WEEKDAYS.index(match.group(2))
        ahead = (target - today.weekday()) % 7
        if match.group(1) == "next":
            # "next friday" = the friday of NEXT week (Monday-based weeks)
            start_of_next_week = today + timedelta(days=7 - today.weekday())
            day = start_of_next_week + timedelta(days=target)
        else:
            day = today + timedelta(days=ahead)
        return joined.replace(match.group(0), " "), day
    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", joined)
    if match:
        try:
            return joined.replace(match.group(0), " "), today.replace(
                year=int(match.group(1)), month=int(match.group(2)), day=int(match.group(3)))
        except ValueError:
            return joined, None
    month_names = "|".join(sorted(MONTHS, key=len, reverse=True))
    match = (re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month_names})\.?(?:\s+(\d{{4}}))?\b", joined) or
             re.search(rf"\b({month_names})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", joined))
    if match:
        a, b, year = match.groups()
        day_number, month = (int(a), MONTHS[b]) if a.isdigit() else (int(b), MONTHS[a])
        try:
            value = today.replace(year=int(year) if year else today.year, month=month, day=day_number)
        except ValueError:
            return joined, None
        if not year:
            # No year given: the nearest such date ("12 March" said in December = next March,
            # said on 14 March = two days ago).
            options = []
            for offset in (-1, 0, 1):
                try:
                    options.append(value.replace(year=today.year + offset))
                except ValueError:                            # 29 February
                    pass
            value = min(options, key=lambda d: abs((d - today).days))
        return joined.replace(match.group(0), " "), value
    return joined, None


def parse_phrase(phrase: str, reference: datetime, timezone: str) -> dict | None:
    """reference: 'now' for the speaker (aware). Returns {"at": aware datetime, "all_day": bool} or None."""
    if reference.tzinfo is None:
        raise ValueError("reference must include a time zone")
    zone = ZoneInfo(timezone)
    now = reference.astimezone(zone)
    text = " " + re.sub(r"\s+", " ", phrase.lower().strip().rstrip(".?!")) + " "

    match = re.fullmatch(r"\s*in\s+(an?|\d+)\s+(\w+)\s*", text)
    if match:
        amount = 1 if match.group(1) in ("a", "an") else int(match.group(1))
        unit = UNITS.get(match.group(2))
        if unit is None:
            return None
        return {"at": now + timedelta(**{unit: amount}), "all_day": False}

    text, clock, bad_clock = _take_time(text)
    if bad_clock:
        return None
    if "tonight" in phrase.lower() and clock is None:
        clock = NAMED_TIMES["tonight"]
    text, day = _take_day(text.replace("tonight", "today"), now.date())
    leftover = re.sub(r"\b(on|at|the|by|of|this)\b", " ", text).strip(" ,")
    if leftover:
        return None                                           # words we did not understand: no guess
    if day is None and clock is None:
        return None
    if day is None:                                           # "at 3pm": today, or tomorrow if passed
        day = now.date()
        if datetime.combine(day, clock, zone) <= now:
            day += timedelta(days=1)
    moment = datetime.combine(day, clock or time(0), zone)
    return {"at": moment, "all_day": clock is None}
