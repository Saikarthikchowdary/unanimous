import pytest

from assistant.storage.search import to_match_query


@pytest.fixture
def filled(store):
    note = store.notes.create({"title": "Café reservation", "body": "Table for four near the office"})
    store.notes.create({"title": "Trip", "body": "केरल सूची: houseboat, tea gardens"})
    task = store.tasks.create({"title": "Book Kestrel reference call", "notes": "ask about the report"})
    conversation = store.conversations.create({"title": "Chat"})
    store.conversations.add_message(conversation["id"], "user", "Remind me about the budget report")
    return store, note, task


def test_finds_notes_tasks_and_messages(filled):
    store, _, _ = filled
    kinds = sorted(hit["kind"] for hit in store.search("report"))
    assert kinds == ["message", "task"]


def test_accents_and_prefixes_still_match(filled):
    store, note, _ = filled
    assert [h["id"] for h in store.search("cafe")] == [note["id"]]
    assert [h["id"] for h in store.search("reserv")] == [note["id"]]


def test_hindi_text_is_searchable(filled):
    store, _, _ = filled
    assert len(store.search("केरल")) == 1


def test_kind_filter(filled):
    store, _, task = filled
    assert [h["id"] for h in store.search("report", kinds=["task"])] == [task["id"]]


def test_title_match_ranks_above_body_match(store):
    in_body = store.notes.create({"title": "Misc", "body": "budget mentioned once"})
    in_title = store.notes.create({"title": "Budget", "body": "numbers"})
    assert [h["id"] for h in store.search("budget")] == [in_title["id"], in_body["id"]]


def test_edits_are_searchable_immediately_and_old_text_is_gone(store):
    note = store.notes.create({"title": "Draft", "body": "apples"})
    store.notes.update(note["id"], {"body": "oranges"})
    assert store.search("apples") == []
    assert len(store.search("oranges")) == 1


def test_results_show_a_snippet_around_the_match(filled):
    store, _, _ = filled
    [hit] = store.search("houseboat")
    assert "[houseboat]" in hit["snippet"]


@pytest.mark.parametrize("nasty", ['"', 'report"', "AND", "a OR", "NEAR(", "*", "-x", "(", "'; DROP TABLE notes; --"])
def test_any_user_text_is_safe(filled, nasty):
    store, _, _ = filled
    store.search(nasty)                                                # must not raise


def test_empty_search_returns_nothing(filled):
    store, _, _ = filled
    assert store.search("   ") == []


def test_match_query_quotes_every_word():
    assert to_match_query('budget "Q1') == '"budget"* """Q1"*'
