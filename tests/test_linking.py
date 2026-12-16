"""The linking rules: what happens to related records when one is deleted (docs/m2-design.md)."""

import pytest

from assistant.storage import NotFoundError


@pytest.fixture
def alpha(store):
    project = store.projects.create({"name": "Alpha"})
    task = store.tasks.create({"title": "Migrate connectors", "project_id": project["id"]})
    note = store.notes.create({"title": "Alpha risks", "body": "vendor delay", "project_id": project["id"]})
    return project, task, note


def test_deleting_a_project_trashes_its_tasks_but_keeps_its_notes(store, alpha):
    project, task, note = alpha
    store.projects.delete(project["id"])

    with pytest.raises(NotFoundError):
        store.tasks.get(task["id"])                                 # task went to the trash with it
    assert store.notes.get(note["id"])["project_id"] == project["id"]   # note kept, link kept for now
    assert store.search("Migrate") == []


def test_restoring_a_project_brings_its_tasks_back(store, alpha):
    project, task, _ = alpha
    store.projects.delete(project["id"])
    store.projects.undelete(project["id"])
    assert store.tasks.get(task["id"])["deleted_at"] is None
    assert [h["kind"] for h in store.search("Migrate")] == ["task"]


def test_a_task_deleted_earlier_stays_deleted_when_the_project_comes_back(store, alpha):
    project, task, _ = alpha
    store.tasks.delete(task["id"])                                  # deleted on its own, earlier
    store.projects.delete(project["id"])
    store.projects.undelete(project["id"])
    with pytest.raises(NotFoundError):
        store.tasks.get(task["id"])


def test_purging_a_project_removes_its_tasks_and_unlinks_its_notes(store, alpha):
    project, task, note = alpha
    store.projects.delete(project["id"])
    store.projects.purge(project["id"])

    with pytest.raises(NotFoundError):
        store.tasks.get(task["id"], include_deleted=True)
    assert store.tasks.history(task["id"]) == []
    assert store.notes.get(note["id"])["project_id"] is None


def test_deleting_a_conversation_hides_its_messages_and_purging_removes_them(store):
    conversation = store.conversations.create({"title": "Week planning"})
    store.conversations.add_message(conversation["id"], "user", "Never schedule anything on Fridays")
    assert len(store.search("Fridays")) == 1

    store.conversations.delete(conversation["id"])
    assert store.search("Fridays") == []

    store.conversations.purge(conversation["id"])
    with store.db.session() as session:
        from sqlalchemy import text
        assert session.execute(text("SELECT count(*) FROM messages")).scalar() == 0


def test_memory_survives_its_conversation_being_purged(store):
    conversation = store.conversations.create({"title": "Prefs"})
    memory = store.memories.create({"content": "Prefers short answers", "conversation_id": conversation["id"],
                                    "source": "conversation", "confidence": 0.9})
    store.conversations.delete(conversation["id"])
    store.conversations.purge(conversation["id"])
    assert store.memories.get(memory["id"])["conversation_id"] is None


def test_adding_a_message_marks_activity_without_a_new_version(store):
    conversation = store.conversations.create({})
    before = store.conversations.get(conversation["id"])
    store.conversations.add_message(conversation["id"], "user", "Good morning")
    after = store.conversations.get(conversation["id"])
    assert after["version"] == before["version"]
    assert after["last_activity_at"] >= before["last_activity_at"]
    assert [m["content"] for m in store.conversations.messages(conversation["id"])] == ["Good morning"]


def test_a_task_deleted_in_the_same_instant_as_its_project_still_stays_deleted(store, alpha, monkeypatch):
    from datetime import UTC, datetime

    from assistant.storage import repository
    frozen = datetime(2026, 3, 2, 10, 15, tzinfo=UTC)               # Windows' clock often repeats a time
    monkeypatch.setattr(repository, "utc_now", lambda: frozen)
    project, task, _ = alpha
    store.tasks.delete(task["id"])                                  # on its own, same clock reading
    store.projects.delete(project["id"])
    store.projects.undelete(project["id"])
    with pytest.raises(NotFoundError):
        store.tasks.get(task["id"])
