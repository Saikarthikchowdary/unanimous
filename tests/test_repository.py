from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from assistant.observability import read_events
from assistant.storage import DataValidationError, NotFoundError

IST = ZoneInfo("Asia/Kolkata")


def test_create_and_get_returns_plain_dictionaries(store):
    note = store.notes.create({"title": "  Alpha kickoff ", "body": "Connector plan", "tags": ["alpha"]})
    again = store.notes.get(note["id"])
    assert isinstance(again, dict)
    assert again["title"] == "Alpha kickoff"
    assert again["version"] == 1
    assert again["tags"] == ["alpha"]


def test_unknown_or_read_only_fields_are_refused(store):
    with pytest.raises(DataValidationError, match="unknown or read-only"):
        store.notes.create({"title": "x", "version": 7})


def test_empty_title_is_refused(store):
    with pytest.raises(DataValidationError, match="must not be empty"):
        store.tasks.create({"title": "   "})


def test_times_without_time_zone_are_refused(store):
    with pytest.raises(DataValidationError, match="time zone"):
        store.events.create({"title": "Sync", "start_at": "2026-03-06T10:00", "end_at": "2026-03-06T11:00"})


def test_times_come_back_in_utc(store):
    event = store.events.create({
        "title": "Beacon weekly sync", "timezone": "Asia/Kolkata",
        "start_at": datetime(2026, 3, 6, 15, 30, tzinfo=IST), "end_at": datetime(2026, 3, 6, 16, 0, tzinfo=IST),
    })
    stored = store.events.get(event["id"])
    assert stored["start_at"].isoformat() == "2026-03-06T10:00:00+00:00"


def test_event_must_end_after_it_starts(store):
    with pytest.raises(DataValidationError, match="end after it starts"):
        store.events.create({"title": "x", "start_at": datetime(2026, 3, 6, 11, tzinfo=IST),
                             "end_at": datetime(2026, 3, 6, 10, tzinfo=IST)})


def test_end_is_compared_in_real_time_not_on_the_wall_clock(store):
    """02:30 -> 03:30 New York on 8 March 2026 reads as one hour, but 02:30 does not exist that
    night: both are 07:30 UTC, so the event would last zero minutes."""
    from zoneinfo import ZoneInfo
    new_york = ZoneInfo("America/New_York")
    with pytest.raises(DataValidationError, match="end after it starts"):
        store.events.create({"title": "x", "start_at": datetime(2026, 3, 8, 2, 30, tzinfo=new_york),
                             "end_at": datetime(2026, 3, 8, 3, 30, tzinfo=new_york),
                             "timezone": "America/New_York"})


def test_completing_and_reopening_a_task_sets_and_clears_completed_at(store):
    task = store.tasks.create({"title": "Send Beacon status"})
    done = store.tasks.update(task["id"], {"status": "done"})
    assert done["completed_at"] is not None
    reopened = store.tasks.update(task["id"], {"status": "todo"})
    assert reopened["completed_at"] is None


def test_bad_status_is_refused_and_nothing_changes(store):
    task = store.tasks.create({"title": "x"})
    with pytest.raises(DataValidationError):
        store.tasks.update(task["id"], {"status": "finished"})
    assert store.tasks.get(task["id"])["status"] == "todo"


def test_every_change_is_in_the_history(store):
    note = store.notes.create({"title": "Vendor notes", "body": "v1"})
    store.notes.update(note["id"], {"body": "v2"})
    store.notes.update(note["id"], {"title": "Vendor notes (Kestrel)"})

    history = store.notes.history(note["id"])
    assert [h["version"] for h in history] == [1, 2, 3]
    assert [h["action"] for h in history] == ["create", "update", "update"]
    assert history[1]["changed_fields"] == ["body"]
    assert history[0]["snapshot"]["body"] == "v1"


def test_restore_an_earlier_version_creates_a_new_version(store):
    """Marcus wants his note back as it was before he rewrote it."""
    note = store.notes.create({"title": "Useful idea", "body": "the original wording"})
    store.notes.update(note["id"], {"body": "rewritten badly"})

    restored = store.notes.restore_version(note["id"], 1)

    assert restored["body"] == "the original wording"
    assert restored["version"] == 3
    assert store.notes.history(note["id"])[-1]["action"] == "restore"
    store.notes.restore_version(note["id"], 2)                           # and the restore can be undone
    assert store.notes.get(note["id"])["body"] == "rewritten badly"


def test_saving_the_same_values_creates_no_new_version(store):
    note = store.notes.create({"title": "Same"})
    assert store.notes.update(note["id"], {"title": "Same"})["version"] == 1


def test_delete_moves_to_trash_and_undelete_brings_it_back(store):
    note = store.notes.create({"title": "Temporary"})
    store.notes.delete(note["id"])

    with pytest.raises(NotFoundError):
        store.notes.get(note["id"])
    assert [n["id"] for n in store.notes.list_items(deleted=True)] == [note["id"]]

    store.notes.undelete(note["id"])
    assert store.notes.get(note["id"])["deleted_at"] is None


def test_purge_only_works_from_the_trash(store):
    note = store.notes.create({"title": "Keep me"})
    with pytest.raises(DataValidationError, match="not in the trash"):
        store.notes.purge(note["id"])
    store.notes.delete(note["id"])
    store.notes.purge(note["id"])
    with pytest.raises(NotFoundError):
        store.notes.get(note["id"], include_deleted=True)
    assert store.notes.history(note["id"]) == []


def test_writes_are_recorded_in_observability_without_content(store, isolated_run):
    store.notes.create({"title": "Private", "body": "bank ref 1234-5678"})
    events = [e for e in read_events(isolated_run.run_dir) if e["event"] == "store.create"]
    assert events and events[0]["details"]["kind"] == "note"
    assert "1234-5678" not in isolated_run.events_file.read_text(encoding="utf-8")


def test_a_failure_part_way_leaves_nothing_behind(store, monkeypatch):
    """The battery dies mid-write: all of the write happens, or none of it."""
    from assistant.storage import search

    def broken_index(*args, **kwargs):
        raise OSError("power lost")

    monkeypatch.setattr(search, "index_record", broken_index)
    with pytest.raises(OSError):
        store.notes.create({"title": "Half written"})
    monkeypatch.undo()

    assert store.notes.list_items() == []
    with store.db.session() as session:
        from sqlalchemy import text
        assert session.execute(text("SELECT count(*) FROM record_history")).scalar() == 0


# ---------- order when times tie (Windows' clock can return the same time for many saves) ----------

def test_paging_through_a_list_shows_every_record_exactly_once(store):
    """With equal updated_at times the database may return ties in any order, so pages could
    repeat or skip records. The id breaks ties (gap G46)."""
    from assistant.storage.models import Task
    created = {store.tasks.create({"title": f"task {i}"})["id"] for i in range(40)}
    with store.db.session() as session:                                        # all saved "at once"
        session.execute(Task.__table__.update().values(updated_at=datetime(2026, 3, 2, 4, 0, tzinfo=UTC)))
    seen = [t["id"] for offset in range(0, 40, 7) for t in store.tasks.list_items(limit=7, offset=offset)]
    assert sorted(seen) == sorted(created)
    assert [t["id"] for t in store.tasks.list_items(limit=40)] == [t["id"] for t in store.tasks.list_items(limit=40)]


def test_messages_keep_the_order_they_were_added_in_even_at_the_same_clock_time(store, monkeypatch):
    from assistant.storage import repository
    frozen = datetime(2026, 3, 2, 4, 0, tzinfo=UTC)
    monkeypatch.setattr(repository, "utc_now", lambda: frozen)
    conversation = store.conversations.create({"title": "order"})
    for number in range(50):
        store.conversations.add_message(conversation["id"], "user", f"message {number}")
    messages = store.conversations.messages(conversation["id"])
    assert [m["content"] for m in messages] == [f"message {n}" for n in range(50)]
    times = [m["created_at"] for m in messages]
    assert times == sorted(times) and len(set(times)) == 50                    # strictly increasing
