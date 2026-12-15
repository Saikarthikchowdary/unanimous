"""M2 against the real seed data (seed guide, M2 row: notes/, tasks/, calendar/, conversations/).

Skipped automatically when the seed folder is not on this machine. If the importer meets a
record shape it does not understand, test_import_has_no_problems lists file, record and keys:
paste that output so the mapping can be fixed.
"""

from datetime import timedelta

import pytest

from assistant.seed import (
    import_old_todo_csv, import_seed, normalise_title, read_json, records_in,
)
from assistant.storage import ConflictError
from tests.seed.helpers import searchable_word

pytestmark = pytest.mark.seed


@pytest.fixture
def imported(store, seed_dir):
    report = import_seed(store, seed_dir)
    return store, report


def test_import_has_no_problems(imported):
    _, report = imported
    assert report.problems == [], "seed records the importer could not read:\n" + "\n".join(report.problems)


def test_every_seed_record_was_imported(imported, seed_dir):
    store, report = imported
    expected = {
        "note": len(records_in(read_json(seed_dir / "notes" / "notes.json"), ("notes", "items"))),
        "task": len(records_in(read_json(seed_dir / "tasks" / "tasks.json"), ("tasks", "items"))),
        "event": len(records_in(read_json(seed_dir / "calendar" / "events.json"), ("events", "items"))),
        "conversation": len(list((seed_dir / "conversations").glob("*.json"))),
    }
    assert {kind: report.created.get(kind, 0) for kind in expected} == expected
    assert len(store.notes.list_items(limit=100_000)) == expected["note"]


def test_importing_twice_creates_nothing_new(imported, seed_dir):
    store, first = imported
    second = import_seed(store, seed_dir)
    assert second.created == {}
    assert sum(second.already_there.values()) == sum(
        v for k, v in first.created.items() if k != "message")


def test_every_note_can_be_found_by_a_word_from_its_title(imported):
    store, _ = imported
    not_found = []
    for note in store.notes.list_items(limit=100_000):
        word = searchable_word(note["title"])
        if word and note["id"] not in {hit["id"] for hit in store.search(word, kinds=["note"], limit=100)}:
            not_found.append(f"{note['title']!r} (searched {word!r})")
    assert not_found == [], "\n".join(not_found)


def test_every_conversation_can_be_found_by_its_messages(imported):
    store, _ = imported
    not_found = []
    for conversation in store.conversations.list_items(limit=100_000):
        messages = store.conversations.messages(conversation["id"])
        assert messages, f"conversation {conversation['title']!r} has no messages"
        word = searchable_word(messages[0]["content"])
        message_ids = {m["id"] for m in messages}
        if word and not message_ids & {hit["id"] for hit in store.search(word, kinds=["message"], limit=200)}:
            not_found.append(f"{conversation['title']!r} (searched {word!r})")
    assert not_found == [], "\n".join(not_found)


def test_imported_events_end_after_they_start_and_are_stored_in_utc(imported):
    store, _ = imported
    for event in store.events.list_items(limit=100_000):
        assert event["end_at"] > event["start_at"], event["title"]
        assert event["start_at"].utcoffset() == timedelta(0)


def test_rewriting_a_seed_note_and_restoring_the_original(imported):
    store, _ = imported
    notes = store.notes.list_items(limit=1)
    if not notes:
        pytest.skip("no notes in the seed")
    note = notes[0]
    store.notes.update(note["id"], {"body": "rewritten in a hurry"})
    restored = store.notes.restore_version(note["id"], 1)
    assert restored["body"] == note["body"]
    assert [h["action"] for h in store.notes.history(note["id"])] == ["create", "update", "restore"]


def test_a_job_and_the_user_editing_the_same_seed_task(imported):
    store, _ = imported
    tasks = store.tasks.list_items(limit=1)
    if not tasks:
        pytest.skip("no tasks in the seed")
    task = tasks[0]
    seen = task["version"]
    # Use priorities this task does NOT have yet: setting the value it already has changes nothing,
    # and then there is nothing to conflict with. (Which task comes first varies between runs.)
    by_job, by_user = [p for p in ("high", "low", "urgent", "normal") if p != task["priority"]][:2]
    store.tasks.update(task["id"], {"priority": by_job}, expected_version=seen, actor="job:triage")
    merged = store.tasks.update(task["id"], {"title": task["title"] + " (checked)"}, expected_version=seen)
    assert merged["priority"] == by_job and merged["title"].endswith("(checked)")
    with pytest.raises(ConflictError):
        store.tasks.update(task["id"], {"priority": by_user}, expected_version=seen)


def test_deleting_and_restoring_a_seed_note_keeps_it_searchable(imported):
    store, _ = imported
    notes = store.notes.list_items(limit=1)
    if not notes:
        pytest.skip("no notes in the seed")
    note = notes[0]
    word = searchable_word(note["title"])
    store.notes.delete(note["id"])
    if word:
        assert note["id"] not in {hit["id"] for hit in store.search(word)}
    store.notes.undelete(note["id"])
    if word:
        assert note["id"] in {hit["id"] for hit in store.search(word, limit=100)}


def test_old_todo_export_adds_no_duplicate_tasks(imported, seed_dir):
    """tasks/ against the older CSV: a task that exists in both must not appear twice.
    (Duplicates *inside* tasks.json are left alone: the seed may contain them on purpose.)"""
    store, _ = imported
    before = {t["id"]: normalise_title(t["title"]) for t in store.tasks.list_items(limit=100_000)}
    report = import_old_todo_csv(store, seed_dir / "tasks" / "old-todo-export.csv")
    assert report.problems == [], "\n".join(report.problems)
    added = [normalise_title(t["title"]) for t in store.tasks.list_items(limit=100_000) if t["id"] not in before]
    doubled = sorted(set(added) & set(before.values())) + sorted({t for t in added if added.count(t) > 1})
    assert doubled == [], f"the CSV import duplicated: {doubled}"
    print(f"old CSV: {len(added)} new task(s), {report.already_there.get('task', 0)} already known")
