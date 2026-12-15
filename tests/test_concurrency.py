"""Two writers on one record (Marcus: a background job and an interactive request at once)."""

import pytest

from assistant.storage import ConflictError, DataStore
from assistant.storage.db import Database


def test_changes_to_different_fields_are_merged(store):
    note = store.notes.create({"title": "Beacon status", "body": "draft"})
    seen = note["version"]                                           # both writers start from v1

    store.notes.update(note["id"], {"body": "edited on the laptop"}, expected_version=seen)
    merged = store.notes.update(note["id"], {"title": "Beacon status (final)"}, expected_version=seen)

    assert merged["title"] == "Beacon status (final)"
    assert merged["body"] == "edited on the laptop"
    assert merged["version"] == 3


def test_changes_to_the_same_field_are_a_conflict(store):
    note = store.notes.create({"title": "Beacon status", "body": "draft"})
    seen = note["version"]
    store.notes.update(note["id"], {"body": "laptop version"}, expected_version=seen)

    with pytest.raises(ConflictError) as error:
        store.notes.update(note["id"], {"body": "phone version"}, expected_version=seen)

    assert error.value.fields == ["body"]
    assert error.value.current_version == 2
    assert store.notes.get(note["id"])["body"] == "laptop version"   # nothing overwritten silently


def test_both_writers_making_the_same_change_is_not_a_conflict(store):
    task = store.tasks.create({"title": "x"})
    store.tasks.update(task["id"], {"status": "done"}, expected_version=1)
    result = store.tasks.update(task["id"], {"status": "done"}, expected_version=1)
    assert result["status"] == "done"


def test_a_write_that_races_another_is_refused_not_lost(store, tmp_path):
    """Another writer saves between our read and our write: the database refuses our save."""
    note = store.notes.create({"title": "Original", "body": ""})
    other_writer = DataStore(Database(store.db.path))
    raced = []

    def check_then_let_other_writer_in(row, changed):
        if not raced:
            raced.append(True)
            other_writer.notes.update(note["id"], {"body": "from the phone"})

    store.notes._check = check_then_let_other_writer_in
    with pytest.raises(ConflictError, match="changed while saving"):
        store.notes.update(note["id"], {"title": "From the laptop"})
    other_writer.close()

    saved = store.notes.get(note["id"])
    assert saved["title"] == "Original"
    assert saved["body"] == "from the phone"
