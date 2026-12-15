"""The seed importer on small hand-made files in several shapes (runs everywhere, no real seed needed)."""

import json

from assistant.seed import import_old_todo_csv, import_seed, parse_seed_time


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def make_seed(root):
    write_json(root / "notes" / "notes.json", {"notes": [
        {"id": "n1", "title": "Kestrel reference call", "content": "Uptime 99.9%", "tags": "vendor, alpha"},
        {"id": "n2", "text": "केरल सूची: houseboat\nsecond line"},
    ]})
    write_json(root / "tasks" / "tasks.json", [
        {"id": "t1", "title": "Send Beacon status", "status": "Completed", "priority": "P1", "due": "2026-03-06"},
        {"id": "t2", "name": "Book flight", "state": "open"},
    ])
    write_json(root / "calendar" / "events.json", {"events": [
        {"id": "e1", "title": "Flight BLR-DEL", "date": "2026-03-02", "start": "22:30", "end": "1:15",
         "timezone": "Asia/Kolkata"},
        {"id": "e2", "summary": "Beacon sync", "start": {"dateTime": "2026-03-06T15:30:00", "timeZone": "Asia/Kolkata"},
         "end": {"dateTime": "2026-03-06T16:00:00"}, "rrule": "FREQ=WEEKLY;BYDAY=FR"},
        {"id": "e3", "title": "Holi", "start": "2026-03-04", "all_day": True},
        {"id": "e4", "title": "Call with London", "start": "2026-03-05T09:00:00+00:00", "duration_minutes": 30},
    ]})
    write_json(root / "conversations" / "c01-morning.json",
               {"title": "Morning greeting", "messages": [
                   {"role": "user", "content": "Good morning!"},
                   {"speaker": "assistant", "text": "Good morning, Meera."}]})
    write_json(root / "conversations" / "c02-list.json",
               [{"from": "Meera", "message": "Never schedule anything on Fridays"}])
    return root


def test_imports_every_shape(store, tmp_path):
    report = import_seed(store, make_seed(tmp_path / "seed"))
    assert report.problems == []
    assert report.created == {"note": 2, "task": 2, "event": 4, "conversation": 2, "message": 3}


def test_field_names_and_values_are_mapped(store, tmp_path):
    import_seed(store, make_seed(tmp_path / "seed"))
    notes = {n["title"]: n for n in store.notes.list_items()}
    assert notes["Kestrel reference call"]["tags"] == ["vendor", "alpha"]
    assert "केरल सूची: houseboat" in notes                       # title taken from the first line
    tasks = {t["title"]: t for t in store.tasks.list_items()}
    assert tasks["Send Beacon status"]["status"] == "done"
    assert tasks["Send Beacon status"]["priority"] == "high"
    assert tasks["Book flight"]["status"] == "todo"


def test_events_times_and_durations(store, tmp_path):
    import_seed(store, make_seed(tmp_path / "seed"))
    events = {e["title"]: e for e in store.events.list_items()}
    flight = events["Flight BLR-DEL"]
    assert (flight["end_at"] - flight["start_at"]).total_seconds() / 60 == 165     # lands after midnight
    assert flight["start_at"].isoformat() == "2026-03-02T17:00:00+00:00"           # 22:30 IST in UTC
    assert events["Beacon sync"]["recurrence"] == "FREQ=WEEKLY;BYDAY=FR"
    assert (events["Holi"]["end_at"] - events["Holi"]["start_at"]).days == 1
    assert (events["Call with London"]["end_at"] - events["Call with London"]["start_at"]).seconds == 1800


def test_importing_twice_does_not_duplicate(store, tmp_path):
    seed = make_seed(tmp_path / "seed")
    import_seed(store, seed)
    again = import_seed(store, seed)
    assert again.created == {}
    assert len(store.notes.list_items()) == 2


def test_unreadable_records_are_reported_with_file_and_keys(store, tmp_path):
    seed = make_seed(tmp_path / "seed")
    write_json(seed / "tasks" / "tasks.json", [{"id": "t9", "title": "x", "status": "kinda done"},
                                               {"id": "t10", "owner": "Karan"}])
    report = import_seed(store, seed)
    assert any("tasks/tasks.json record t9: unknown status 'kinda done'" in p for p in report.problems)
    assert any("record t10: no title field (keys: ['id', 'owner'])" in p for p in report.problems)
    assert report.created["note"] == 2                                  # the rest still imported


def test_missing_files_are_reported_not_crashing(store, tmp_path):
    report = import_seed(store, tmp_path / "empty-seed")
    assert any("notes/notes.json: file not found" in p for p in report.problems)


def test_old_todo_csv_skips_tasks_that_already_exist(store, tmp_path):
    import_seed(store, make_seed(tmp_path / "seed"))
    csv_file = tmp_path / "old-todo-export.csv"
    csv_file.write_text("Task,Status,Due\nSend  Beacon status!,done,2026-03-06\nRenew insurance,open,\n",
                        encoding="utf-8")
    report = import_old_todo_csv(store, csv_file)
    assert report.problems == []
    assert report.created == {"task": 1}
    assert report.already_there == {"task": 1}


def test_seed_times_without_zone_use_ist():
    assert parse_seed_time("2026-03-02 10:00").isoformat() == "2026-03-02T10:00:00+05:30"
    assert parse_seed_time("2026-03-02T04:30:00Z").isoformat() == "2026-03-02T04:30:00+00:00"
    assert parse_seed_time("not a date") is None


# ---------- found by the real seed on laptop2 (gap G44) ----------

def test_hand_written_due_days():
    from datetime import date

    from assistant.seed import parse_loose_day
    assert parse_loose_day("27/02/2026") == date(2026, 2, 27)
    assert parse_loose_day("02/03/2026") == date(2026, 3, 2)                      # day first
    assert parse_loose_day("02/03/2026", day_first=False) == date(2026, 2, 3)
    assert parse_loose_day("15-Mar") == date(2026, 3, 15)                         # nearest 15 March
    assert parse_loose_day("Mar 15") == date(2026, 3, 15)
    assert parse_loose_day("15 March 2027") == date(2027, 3, 15)
    assert parse_loose_day("2026-02-27") == date(2026, 2, 27)
    for not_exact in ("fri", "Jul 2026", "soon", "31/02/2026", "15-Foo"):
        assert parse_loose_day(not_exact) is None, not_exact


def test_day_order_is_decided_for_the_whole_file():
    from assistant.seed import day_first_order
    assert day_first_order(["27/02/2026", "02/03/2026"]) is True
    assert day_first_order(["02/27/2026", "02/03/2026"]) is False
    assert day_first_order(["02/03/2026"]) is True                                # no proof: India's order


def test_old_csv_with_loose_due_dates_imports_every_row(store, tmp_path):
    path = tmp_path / "old-todo-export.csv"
    path.write_text("Done,Due,List,Notes,Task\n"
                    "no,27/02/2026,Work,,Send status\n"
                    "no,02/03/2026,Work,,Book venue\n"
                    "no,15-Mar,Personal,,Renew photos\n"
                    "no,fri,Work,call first,Ping Arjun\n"
                    "no,Jul 2026,Personal,,Plan trip\n", encoding="utf-8")
    report = import_old_todo_csv(store, path)
    assert report.problems == []
    assert report.created == {"task": 5}
    tasks = {t["title"]: t for t in store.tasks.list_items()}
    assert tasks["Book venue"]["due_at"] == parse_seed_time("2026-03-02")       # 2 March, India time
    assert tasks["Ping Arjun"]["due_at"] is None
    assert tasks["Ping Arjun"]["notes"] == "call first\nOld due date (not exact, left out): fri"
    assert len(report.warnings) == 2 and "'fri'" in report.warnings[0] and "'Jul 2026'" in report.warnings[1]


def test_event_starting_in_a_daylight_saving_gap_moves_forward_and_keeps_its_length(store, tmp_path):
    from datetime import UTC, datetime
    write_json(tmp_path / "seed" / "calendar" / "events.json", [
        {"id": "gap", "title": "Cutover rehearsal", "timezone": "America/New_York",
         "start": "2026-03-08T02:30:00", "end": "2026-03-08T03:30:00"}])     # 02:00-03:00 is skipped
    report = import_seed(store, tmp_path / "seed")
    assert not [p for p in report.problems if "events.json" in p] and report.created["event"] == 1
    event = store.events.list_items()[0]
    assert event["start_at"] == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)          # 03:30 New York (EDT)
    assert event["end_at"] == datetime(2026, 3, 8, 8, 30, tzinfo=UTC)            # one hour, as planned
    assert any("does not exist" in w for w in report.warnings)


def test_repeat_rule_given_as_an_object_with_skipped_dates(store, tmp_path):
    """The real seed's shape: "recurrence": {"rrule": "...", "exdates": [...]} (gap G45)."""
    write_json(tmp_path / "seed" / "calendar" / "events.json", [
        {"id": "ev-001", "title": "Standup", "timezone": "Asia/Kolkata", "attendees": ["Meera"],
         "start": "2026-03-02T10:00:00", "end": "2026-03-02T10:30:00",
         "recurrence": {"rrule": "FREQ=WEEKLY;BYDAY=MO;COUNT=4",
                        "exdates": ["2026-03-09", "2026-03-16T10:00:00", "2026-03-17"]}},
        {"id": "ev-002", "title": "Review", "timezone": "Asia/Kolkata",
         "start": "2026-03-04T15:00:00", "end": "2026-03-04T16:00:00",
         "recurrence": "RRULE:FREQ=WEEKLY;COUNT=3\nEXDATE:20260311T093000Z"}])    # 15:00 IST in UTC
    report = import_seed(store, tmp_path / "seed")
    assert not [p for p in report.problems if "events.json" in p]
    events = {e["title"]: e for e in store.events.list_items()}
    assert events["Standup"]["recurrence"] == "FREQ=WEEKLY;BYDAY=MO;COUNT=4"
    assert events["Standup"]["exceptions"] == {"2026-03-09T10:00": {"cancelled": True},
                                               "2026-03-16T10:00": {"cancelled": True}}
    assert any("2026-03-17" in w for w in report.warnings)                        # not a Monday: left out
    assert events["Review"]["exceptions"] == {"2026-03-11T15:00": {"cancelled": True}}
