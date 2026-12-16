from datetime import timedelta

import pytest

from assistant.domain import utc_now
from assistant.observability import read_events
from assistant.storage import NotFoundError, retention

RULES = {"retention_days": 365, "trash_days": 30}


def a_year_and_more_later():
    return utc_now() + timedelta(days=400)


def test_preview_changes_nothing(store):
    task = store.tasks.create({"title": "Old done task"})
    store.tasks.update(task["id"], {"status": "done"})

    plan = retention.preview(store, a_year_and_more_later(), **RULES)

    assert [i["id"] for i in plan["to_trash"]] == [task["id"]]
    assert store.tasks.get(task["id"])["deleted_at"] is None


def test_finished_tasks_go_to_trash_but_open_ones_stay(store):
    done = store.tasks.create({"title": "Finished"})
    store.tasks.update(done["id"], {"status": "done"})
    still_open = store.tasks.create({"title": "Still open"})

    retention.apply(store, a_year_and_more_later(), **RULES)

    with pytest.raises(NotFoundError):
        store.tasks.get(done["id"])
    assert store.tasks.get(still_open["id"])["deleted_at"] is None
    assert store.tasks.history(done["id"])[-1]["actor"] == "retention"


def test_idle_conversations_go_to_trash_unless_pinned(store):
    idle = store.conversations.create({"title": "Old chat"})
    pinned = store.conversations.create({"title": "Keep this", "pinned": True})

    retention.apply(store, a_year_and_more_later(), **RULES)

    assert [c["id"] for c in store.conversations.list_items(deleted=True)] == [idle["id"]]
    assert store.conversations.get(pinned["id"])["deleted_at"] is None


def test_notes_are_never_removed_by_age(store):
    note = store.notes.create({"title": "A year-old scrap"})
    retention.apply(store, utc_now() + timedelta(days=3000), **RULES)
    assert store.notes.get(note["id"])["deleted_at"] is None


def test_trash_is_emptied_after_trash_days(store):
    note = store.notes.create({"title": "Deleted long ago"})
    store.notes.delete(note["id"])

    retention.apply(store, utc_now() + timedelta(days=10), **RULES)
    assert store.notes.list_items(deleted=True)                        # still restorable at day 10

    retention.apply(store, utc_now() + timedelta(days=31), **RULES)
    with pytest.raises(NotFoundError):
        store.notes.get(note["id"], include_deleted=True)


def test_expiring_soon_warns_a_week_ahead(store):
    task = store.tasks.create({"title": "Finishing soon"})
    store.tasks.update(task["id"], {"status": "done"})

    plan = retention.preview(store, utc_now() + timedelta(days=360), **RULES)

    assert plan["to_trash"] == []
    assert [i["id"] for i in plan["expiring_soon"]] == [task["id"]]


def test_old_history_is_pruned_but_the_newest_entry_is_kept(store):
    note = store.notes.create({"title": "v1"})
    store.notes.update(note["id"], {"title": "v2"})
    store.notes.update(note["id"], {"title": "v3"})

    counts = retention.apply(store, a_year_and_more_later(), **RULES)

    assert counts["history_entries_removed"] == 2
    assert [h["version"] for h in store.notes.history(note["id"])] == [3]


def test_old_run_folders_are_removed_but_not_the_current_one(store, tmp_path, isolated_run):
    runs_dir = isolated_run.runs_dir
    (runs_dir / "2020-01-01" / "old-run").mkdir(parents=True)
    (runs_dir / "not-a-date").mkdir()

    counts = retention.apply(store, utc_now(), **RULES, runs_dir=runs_dir)

    assert counts["run_day_folders_removed"] == 1
    assert isolated_run.run_dir.exists()
    assert (runs_dir / "not-a-date").exists()


def test_retention_is_recorded_in_observability(store, isolated_run):
    retention.apply(store, utc_now(), **RULES)
    [entry] = [e for e in read_events(isolated_run.run_dir) if e["event"] == "retention.apply"]
    assert entry["details"]["moved_to_trash"] == 0


def test_rules_can_be_read_in_plain_words():
    text = retention.describe_rules(365, 30)
    assert "Finished or cancelled tasks go to the trash 365 days" in text
    assert "deleted for good after 30 days" in text


def test_old_finished_work_goes_but_waiting_work_and_unread_notifications_stay(store):
    """Rules 8-11 (M4)."""
    long_ago = utc_now() - timedelta(days=400)
    done, _ = store.jobs.enqueue("t.done", {}, now=long_ago)
    store.jobs.claim("w", long_ago, 60)
    store.jobs.succeed(done["id"], "w", long_ago)
    waiting, _ = store.jobs.enqueue("t.wait", {}, now=long_ago, run_at=long_ago)
    read = store.notifications.add("reminder", "seen", now=long_ago)
    store.notifications.mark_read(read["id"], long_ago)
    unread = store.notifications.add("reminder", "not seen yet", now=long_ago)
    counts = retention.apply(store, utc_now(), **RULES)
    assert counts["jobs_removed"] == 1 and counts["notifications_removed"] == 1
    assert store.jobs.get(waiting["id"])["status"] == "queued"
    assert [n["id"] for n in store.notifications.list_items()[0]] == [unread["id"]]
    text = retention.describe_rules(365, 30)
    assert "Waiting or running work is never removed" in text and "Unread ones stay" in text
