import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from assistant.domain import DomainError, Event, Note, Task, TaskStatus, clean_text

IST = ZoneInfo("Asia/Kolkata")
SNIPPETS = Path(__file__).parent / "fixtures" / "text_snippets.txt"


def test_late_night_flight_that_lands_after_midnight():
    # Departs 22:30 IST on 2 March, lands 01:15 IST on 3 March.
    flight = Event(
        title="Flight BLR -> DEL",
        start=datetime(2026, 3, 2, 22, 30, tzinfo=IST),
        end=datetime(2026, 3, 3, 1, 15, tzinfo=IST),
        timezone="Asia/Kolkata",
    )
    assert flight.duration_minutes == 165
    assert flight.start.tzinfo is not None and flight.start.utcoffset() == timedelta(0)  # stored in UTC
    assert flight.local_end().date().isoformat() == "2026-03-03"                        # shown in IST


def test_event_that_ends_before_it_starts_is_refused():
    with pytest.raises(DomainError, match="end after it starts"):
        Event("Bad", datetime(2026, 3, 3, 1, 0, tzinfo=IST), datetime(2026, 3, 2, 23, 0, tzinfo=IST))


def test_times_without_a_time_zone_are_refused():
    with pytest.raises(DomainError, match="must include a time zone"):
        Event("Naive", datetime(2026, 3, 2, 10, 0), datetime(2026, 3, 2, 11, 0))


def test_note_saved_by_release_one_still_opens():
    old_saved_note = {
        "schema_version": 1,
        "id": "abc",
        "title": "Alpha kickoff",
        "text": "Discussed connector plan",
        "created_at": "2026-01-05T09:00:00+05:30",
        "updated_at": "2026-01-05T09:00:00+05:30",
    }
    note = Note.from_dict(old_saved_note)
    assert note.body == "Discussed connector plan"
    assert note.tags == []
    assert note.schema_version == 2


def test_note_from_a_newer_release_gives_a_clear_error():
    with pytest.raises(DomainError, match="newer version"):
        Note.from_dict({"schema_version": 99, "title": "x"})


def test_odd_characters_round_trip_unchanged():
    for line in SNIPPETS.read_text(encoding="utf-8").splitlines():
        note = Note(title="snippet", body=line)
        saved = json.dumps(note.to_dict(), ensure_ascii=False)
        assert Note.from_dict(json.loads(saved)).body == clean_text(line)


def test_long_pasted_text_is_kept_whole():
    long_text = "मीरा " * 20_000
    assert Note(title="long", body=long_text).body == long_text


def test_control_characters_are_removed_but_newlines_kept():
    assert clean_text("a\x00b\r\nc\x07") == "ab\nc"


def test_printing_a_note_does_not_show_its_content():
    note = Note(title="Private", body="bank ref 1234-5678")
    assert "1234-5678" not in repr(note)


def test_task_round_trip_keeps_status_and_due_time():
    task = Task(title="Send Beacon status", status="in_progress",
                due_at=datetime(2026, 3, 6, 17, 0, tzinfo=IST))
    again = Task.from_dict(task.to_dict())
    assert again.status is TaskStatus.IN_PROGRESS
    assert again.due_at == task.due_at
