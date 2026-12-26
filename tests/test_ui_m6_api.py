"""UI M6 additions (docs/ui/gap-log.md U-B11..U-B13): what each document search found, a question
set kept in the app, and marking which side of a contradiction is right."""

from langchain_core.messages import ToolMessage

from assistant.llm.fake import ToolCall
from tests.m6_helpers import V2
from tests.test_knowledge_api import chat, lib  # noqa: F401 - the fixture


def test_a_reply_says_what_each_search_found(lib):
    lib.script.add("fake-big", ToolCall("search_documents", {"query": "how long do refunds take"}),
                   "Refunds take 7 working days [S1].")
    found = chat(lib, "documents", "How long do refunds take?")
    assert found["searches"] == [{"query": "how long do refunds take", "enough": True, "no_access": False,
                                  "best_relevance": found["searches"][0]["best_relevance"],
                                  "min_relevance": found["searches"][0]["min_relevance"]}]
    assert found["sources"][0]["why"].startswith("keyword") and found["sources"][0]["relevance"] > 0

    lib.script.add("fake-big", ToolCall("search_documents", {"query": "office wifi password pune"}),
                   "The documents do not say.")
    missing = chat(lib, "documents", "What is the wifi password?")
    assert missing["searches"][0]["enough"] is False
    assert missing["sources"] == [] and missing["cited"] == []


def test_the_question_set_is_kept_and_scored(lib):
    assert lib.client.get(f"{V2}/knowledge/eval/questions").json()["questions"] == []
    assert lib.client.post(f"{V2}/knowledge/eval", json={}).status_code == 422
    saved = lib.client.put(f"{V2}/knowledge/eval/questions", json={"name": "mine", "questions": [
        {"id": "refunds", "question": "How long do refunds take?", "expect": {"sources": ["faq.html"]}},
        {"id": "wifi", "question": "What is the wifi password at the Pune office?", "expect": {"none": True}}]})
    assert saved.status_code == 200 and saved.json()["hash"]
    assert lib.client.get(f"{V2}/knowledge/eval/questions").json()["name"] == "mine"
    run = lib.client.post(f"{V2}/knowledge/eval", json={"label": "from the app"}).json()
    assert run["question_set"] == "mine" and run["scores"]["questions"] == 2
    twice = lib.client.put(f"{V2}/knowledge/eval/questions", json={"questions": [
        {"id": "a", "question": "x", "expect": {}}, {"id": "a", "question": "y", "expect": {}}]})
    assert twice.status_code == 422


def test_marking_a_side_keeps_both_and_tells_the_assistant(lib):
    conflict = lib.client.get(f"{V2}/knowledge/conflicts").json()[0]
    decided = lib.client.post(f"{V2}/knowledge/conflicts/{conflict['id']}/decide", json={"correct": "a"})
    assert decided.json()["status"] == "a_correct"
    assert lib.client.get(f"{V2}/knowledge/conflicts").json() == []                 # no longer open
    every = lib.client.get(f"{V2}/knowledge/conflicts", params={"status": "all"}).json()
    assert every[0]["statement_a"] and every[0]["statement_b"]                       # both still there

    lib.script.add("fake-big", ToolCall("search_documents", {"query": "paid annual leave days per year"}), "24 [S1].")
    answer = chat(lib, "documents", "How much leave?")
    told = [m.content for m in lib.script.calls[-1]["messages"] if isinstance(m, ToolMessage)][0]
    assert "decided by the user" in told and conflict["a"]["path"] in told
    assert answer["conflicts"][0]["status"] == "a_correct"
    reopened = lib.client.post(f"{V2}/knowledge/conflicts/{conflict['id']}/reopen")
    assert reopened.json()["status"] == "open"
    assert lib.client.post(f"{V2}/knowledge/conflicts/{conflict['id']}/decide", json={"correct": "c"}).status_code == 422
