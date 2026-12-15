"""Repeating events: wall-clock repetition across clock changes, exceptions, edge cases."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from assistant.recurrence import (
    RecurrenceError, find_clashes, normalise_rule, occurrences, validate_event,
)

NY = ZoneInfo("America/New_York")
MARCH = (datetime(2026, 3, 1, tzinfo=UTC), datetime(2026, 4, 1, tzinfo=UTC))


def weekly(**extra):
    # Mondays 10:00-11:00 New York. US clocks go forward on Sunday 8 March 2026.
    event = {"id": "e1", "title": "Weekly sync", "timezone": "America/New_York",
             "start_at": datetime(2026, 3, 2, 10, 0, tzinfo=NY), "end_at": datetime(2026, 3, 2, 11, 0, tzinfo=NY),
             "recurrence": "FREQ=WEEKLY;BYDAY=MO;COUNT=5", "exceptions": {}}
    event.update(extra)
    return event


def test_weekly_meeting_keeps_its_local_time_across_the_clock_change():
    found = occurrences(weekly(), *MARCH)
    assert [o["start_local"][11:16] for o in found] == ["10:00"] * 5             # same wall clock...
    assert [o["start_at"].hour for o in found] == [15, 14, 14, 14, 14]            # ...so UTC moves
    assert all(o["end_at"] - o["start_at"] == found[0]["end_at"] - found[0]["start_at"] for o in found)


def test_one_week_moved_and_one_week_cancelled():
    event = weekly(exceptions={
        "2026-03-16T10:00": {"start_at": "2026-03-17T14:00:00+00:00", "end_at": "2026-03-17T15:00:00+00:00"},
        "2026-03-23T10:00": {"cancelled": True},
    })
    validate_event(event)
    found = {o["occurrence"]: o for o in occurrences(event, *MARCH)}
    assert "2026-03-23T10:00" not in found
    assert found["2026-03-16T10:00"]["moved"] and found["2026-03-16T10:00"]["start_at"].day == 17
    assert len(found) == 4


def test_an_occurrence_moved_into_the_window_is_found():
    event = weekly(exceptions={"2026-03-30T10:00": {"start_at": "2026-03-27T14:00:00+00:00",
                                                     "end_at": "2026-03-27T15:00:00+00:00"}})
    found = occurrences(event, datetime(2026, 3, 26, tzinfo=UTC), datetime(2026, 3, 28, tzinfo=UTC))
    assert [o["occurrence"] for o in found] == ["2026-03-30T10:00"]


def test_exception_for_a_time_the_event_does_not_happen_is_refused():
    with pytest.raises(RecurrenceError, match="does not happen"):
        validate_event(weekly(exceptions={"2026-03-17T10:00": {"cancelled": True}}))


def test_local_time_skipped_by_the_clock_change_moves_forward():
    # 02:30 does not exist in New York on 8 March 2026 (02:00 -> 03:00).
    event = weekly(start_at=datetime(2026, 3, 7, 2, 30, tzinfo=NY), end_at=datetime(2026, 3, 7, 3, 0, tzinfo=NY),
                   recurrence="FREQ=DAILY;COUNT=3")
    day_of_change = occurrences(event, *MARCH)[1]
    assert day_of_change["start_local"].startswith("2026-03-08T03:30")


def test_local_time_that_happens_twice_means_the_first_one():
    # 01:30 happens twice in New York on 1 November 2026 (02:00 -> 01:00).
    event = weekly(start_at=datetime(2026, 10, 31, 1, 30, tzinfo=NY), end_at=datetime(2026, 10, 31, 2, 0, tzinfo=NY),
                   recurrence="FREQ=DAILY;COUNT=2")
    second = occurrences(event, datetime(2026, 10, 30, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC))[1]
    assert second["start_at"] == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)          # 01:30 EDT (-04:00)


def test_until_in_utc_works_with_local_repetition():
    event = weekly(recurrence="FREQ=WEEKLY;BYDAY=MO;UNTIL=20260317T000000Z")
    assert len(occurrences(event, *MARCH)) == 3


def test_india_has_no_clock_change_so_utc_stays_put():
    ist = ZoneInfo("Asia/Kolkata")
    event = weekly(timezone="Asia/Kolkata", start_at=datetime(2026, 3, 2, 10, tzinfo=ist),
                   end_at=datetime(2026, 3, 2, 11, tzinfo=ist))
    assert {o["start_at"].hour for o in occurrences(event, *MARCH)} == {4}


def test_rules_from_other_shapes_are_normalised():
    assert normalise_rule("RRULE:FREQ=WEEKLY;BYDAY=MO") == "FREQ=WEEKLY;BYDAY=MO"
    assert normalise_rule({"freq": "weekly", "days": ["monday", "thursday"], "count": 4}) == \
        "FREQ=WEEKLY;BYDAY=MO,TH;COUNT=4"
    assert normalise_rule("weekly") == "FREQ=WEEKLY"
    assert normalise_rule(None) is None
    with pytest.raises(RecurrenceError):
        normalise_rule("every other tuesday")


def test_window_limits_protect_against_huge_answers():
    with pytest.raises(RecurrenceError):
        occurrences(weekly(), datetime(2026, 1, 1, tzinfo=UTC), datetime(2028, 1, 1, tzinfo=UTC))


def test_clashes_use_real_time_not_wall_clock():
    ist, london = ZoneInfo("Asia/Kolkata"), ZoneInfo("Europe/London")
    # Both say "10:00" but in different zones: no clash.
    a = {"id": "a", "title": "A", "timezone": "Asia/Kolkata", "start_at": datetime(2026, 3, 9, 10, tzinfo=ist),
         "end_at": datetime(2026, 3, 9, 11, tzinfo=ist)}
    b = {"id": "b", "title": "B", "timezone": "Europe/London", "start_at": datetime(2026, 3, 9, 10, tzinfo=london),
         "end_at": datetime(2026, 3, 9, 11, tzinfo=london)}
    # 15:30 India == 10:00 London: a real clash with B, though the clocks read differently.
    c = {"id": "c", "title": "C", "timezone": "Asia/Kolkata", "start_at": datetime(2026, 3, 9, 15, 30, tzinfo=ist),
         "end_at": datetime(2026, 3, 9, 16, 0, tzinfo=ist)}
    items = [o for e in (a, b, c) for o in occurrences(e, *MARCH)]
    pairs = {frozenset((x["first"]["event_id"], x["second"]["event_id"])) for x in find_clashes(items)}
    assert pairs == {frozenset({"b", "c"})}


def test_rule_wrapped_in_an_object():
    import pytest

    from assistant.recurrence import RecurrenceError, normalise_rule
    assert normalise_rule({"rrule": "RRULE:FREQ=WEEKLY;BYDAY=MO"}) == "FREQ=WEEKLY;BYDAY=MO"
    with pytest.raises(RecurrenceError, match="more than a rule"):                  # never drop dates silently
        normalise_rule({"rrule": "FREQ=WEEKLY", "exdates": ["2026-03-09"]})
