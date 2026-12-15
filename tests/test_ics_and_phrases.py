"""Reading another calendar tool's .ics export, and everyday date phrases."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from assistant.ics import parse_duration, parse_ics
from assistant.timephrases import parse_phrase

ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Partner Tool//EN
BEGIN:VEVENT
UID:standup-1
SUMMARY:Partner standup\\, daily
DTSTART;TZID=Europe/London:20260302T090000
DTEND;TZID=Europe/London:20260302T091500
RRULE:FREQ=DAILY;COUNT=10
EXDATE;TZID=Europe/London:20260304T090000
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:ignored
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:standup-1
RECURRENCE-ID;TZID=Europe/London:20260305T090000
DTSTART;TZID=Europe/London:20260305T110000
DTEND;TZID=Europe/London:20260305T111500
END:VEVENT
BEGIN:VEVENT
UID:offsite
SUMMARY:Offsite
DTSTART;VALUE=DATE:20260320
DTEND;VALUE=DATE:20260321
END:VEVENT
BEGIN:VEVENT
UID:call
SUMMARY:Call
DTSTART:20260310T130000Z
DURATION:PT45M
LOCATION:Zoom
END:VEVENT
BEGIN:VEVENT
UID:broken
SUMMARY:No start
END:VEVENT
END:VCALENDAR
"""


def test_ics_events_exceptions_and_problems():
    events, problems = parse_ics(ICS, default_zone="Asia/Kolkata")
    found = dict(events)
    standup = found["standup-1"]
    assert standup["title"] == "Partner standup, daily" and standup["timezone"] == "Europe/London"
    assert standup["recurrence"] == "FREQ=DAILY;COUNT=10"
    assert standup["exceptions"]["2026-03-04T09:00"] == {"cancelled": True}
    assert standup["exceptions"]["2026-03-05T09:00"]["start_at"].startswith("2026-03-05T11:00")
    assert found["offsite"]["end_at"] - found["offsite"]["start_at"] == (
        datetime(2026, 3, 21) - datetime(2026, 3, 20))
    assert found["call"]["end_at"] == datetime(2026, 3, 10, 13, 45, tzinfo=UTC)
    assert found["call"]["location"] == "Zoom" and "recurrence" not in found["call"]
    assert len(problems) == 1 and "broken" in problems[0]


def test_ics_folded_lines_and_windows_zone_names():
    text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:x\r\nSUMMARY:A very long title that the export\r\n  folded\r\n"
            "DTSTART;TZID=India Standard Time:20260302T100000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    [(uid, event)], problems = parse_ics(text)
    assert event["title"] == "A very long title that the export folded"
    assert event["timezone"] == "Asia/Kolkata" and problems == []


def test_durations():
    assert parse_duration("PT1H30M").total_seconds() == 5400
    assert parse_duration("P1W").days == 7


REF = datetime(2026, 3, 4, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))          # a Wednesday


@pytest.mark.parametrize("phrase, expected, all_day", [
    ("tomorrow at 3pm", "2026-03-05T15:00", False),
    ("next Friday", "2026-03-13T00:00", True),
    ("this friday 9:30 am", "2026-03-06T09:30", False),
    ("Friday", "2026-03-06T00:00", True),
    ("in 2 hours", "2026-03-04T12:00", False),
    ("in a week", "2026-03-11T10:00", False),
    ("12 March", "2026-03-12T00:00", True),
    ("March 2", "2026-03-02T00:00", True),                 # nearest: two days ago, not next year
    ("at 9am", "2026-03-05T09:00", False),                 # 9am today has passed -> tomorrow
    ("2026-03-20 at 18:00", "2026-03-20T18:00", False),
    ("day after tomorrow morning", "2026-03-06T09:00", False),
])
def test_phrases_understood(phrase, expected, all_day):
    result = parse_phrase(phrase, REF, "Asia/Kolkata")
    assert result["at"].strftime("%Y-%m-%dT%H:%M") == expected and result["all_day"] is all_day


@pytest.mark.parametrize("phrase", ["sometime next week", "end of month", "EOD", "25:00", "13pm",
                                    "the 31st of February", "after lunch"])
def test_phrases_not_understood_are_not_guessed(phrase):
    assert parse_phrase(phrase, REF, "Asia/Kolkata") is None
