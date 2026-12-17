"""M7: long-term memory about the user - learned from conversations with the user's words, a
confidence and its reason; tidied (duplicates merged, conflicts settled or put to the user, old
facts expired, facts that documents contradict flagged); under the user's control (confirm,
correct, forget, forget for good, pause); and "why do you believe this?"."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from assistant.knowledge.models import FakeModels
from assistant.llm.fake import ToolCall
from tests.m7_helpers import Brain, message_text

SAID = "I live in Pune and I lead the Beacon project. Keep answers short please."
LEARNED = {"facts": [
    {"content": "Omar lives in Pune", "category": "fact", "subject": "home city", "quote": "I live in Pune",
     "stated": True, "valid_until": None},
    {"content": "Omar prefers short answers", "category": "preference", "subject": "answer length",
     "quote": "Keep answers short please", "stated": True},
    {"content": "Omar manages the Beacon team", "category": "fact", "subject": "role",
     "quote": "I lead the Beacon project", "stated": False},
    {"content": "Omar loves cats", "category": "fact", "subject": "pets", "quote": "I love cats", "stated": True},
]}


@pytest.fixture
def omar(make_llm):
    api = make_llm(user_name="Omar")
    api.brain = Brain(api.script, fallback=lambda messages: "Noted.")
    api.brain.on("memory_learn", LEARNED)
    return api


def chat(api, message: str, conversation_id: str | None = None) -> dict:
    response = api.client.post("/api/v2/assistants/general/chat",
                               json={"message": message, "conversation_id": conversation_id})
    assert response.status_code == 200, response.text
    return response.json()


def learn_now(api, conversation_id: str) -> dict:
    job, _ = api.services.jobs.enqueue("memory.learn", {"conversation_id": conversation_id})
    api.services.jobs.run_due()
    return api.services.jobs.get(job["id"])["result"]


def system_prompt_of_last_chat(api) -> str:
    chats = [c for c in api.script.calls if not message_text(c["messages"][0]).startswith("STEP:")]
    return message_text(chats[-1]["messages"][0])


def memory(api, content: str, **values) -> dict:
    created = api.services.memories.create({"content": content, "category": "fact", "source": "conversation",
                                            "confidence": 0.9, "confidence_reason": "you said it directly", **values})
    return created


def set_created(api, memory_id: str, when: datetime) -> None:
    from assistant.storage.models import Memory

    with api.services.store.db.session() as session:
        session.get(Memory, memory_id).created_at = when


def test_facts_are_learned_from_what_the_user_said_with_source_and_confidence(omar):
    reply = chat(omar, SAID)
    jobs = omar.services.store.jobs.list_items(None, "memory.learn", 10, 0)[0]
    assert len(jobs) == 1                                         # queued after the turn, for a little later
    report = learn_now(omar, reply["conversation_id"])
    assert [f["content"] for f in report["learned"]] == ["Omar lives in Pune", "Omar prefers short answers",
                                                         "Omar manages the Beacon team"]
    assert report["skipped"] == [{"content": "Omar loves cats", "why": "its quote is not in your messages"}]
    items = {m["content"]: m for m in omar.client.get("/api/v2/memories").json()}
    assert items["Omar lives in Pune"]["confidence"] == 0.9
    assert items["Omar manages the Beacon team"]["confidence"] == 0.6
    assert items["Omar lives in Pune"]["source_quote"] == "I live in Pune"
    why = omar.client.get(f"/api/v2/memories/{items['Omar lives in Pune']['id']}/why").json()
    assert "something you said in a conversation" in why["answer"] and '"I live in Pune"' in why["answer"]
    assert "you said it directly" in why["answer"] and "I use it in every assistant" in why["answer"]
    assert why["history"][0]["by"] == "memory-learning"
    # the next conversation (any assistant) knows it; an inferred fact says so
    chat(omar, "What should I wear today?")
    prompt = system_prompt_of_last_chat(omar)
    assert "Omar lives in Pune" in prompt and "Omar manages the Beacon team (inferred, not certain)" in prompt
    assert "Omar prefers short answers" in prompt
    # learning again reads only the new messages
    again = learn_now(omar, reply["conversation_id"])
    assert again["messages_read"] == 0


def test_learning_can_be_paused(omar):
    assert omar.client.put("/api/v2/memories/learning", json={"paused": True}).json()["paused"] is True
    reply = chat(omar, SAID)
    assert omar.services.store.jobs.list_items(None, "memory.learn", 10, 0)[0] == []
    report = learn_now(omar, reply["conversation_id"])
    assert report["paused"] is True and omar.client.get("/api/v2/memories").json() == []
    omar.client.put("/api/v2/memories/learning", json={"paused": False})
    assert learn_now(omar, reply["conversation_id"])["learned"]


def test_tidy_merges_settles_expires_and_sets_aside(omar):
    now = datetime.now(timezone.utc)
    pune = memory(omar, "Omar lives in Pune", subject="home city")
    pune_again = memory(omar, "Omar lives in Pune city", confidence=0.6)
    learned_team = memory(omar, "Omar's team has 6 people", subject="team size")
    told_team = omar.client.post("/api/v2/memories", json={"content": "Omar's team has 9 people",
                                                           "subject": "team size"}).json()
    old_boss = memory(omar, "Omar reports to Asha", subject="manager")
    new_boss = memory(omar, "Omar reports to Priya", subject="manager")
    set_created(omar, old_boss["id"], now - timedelta(days=40))
    vim = memory(omar, "Omar edits code in vim", subject="editor")
    vscode = memory(omar, "Omar edits code in VS Code", subject="editor")
    trip = memory(omar, "Omar is in Goa this week", valid_until=now - timedelta(days=1))
    guess = memory(omar, "Omar likes cricket", confidence=0.6)
    set_created(omar, guess["id"], now - timedelta(days=200))

    job, _ = omar.services.jobs.enqueue("memory.tidy", {})
    omar.services.jobs.run_due()
    report = omar.services.jobs.get(job["id"])["result"]
    status = {m["id"]: m for m in omar.client.get("/api/v2/memories").json()}
    assert status[pune_again["id"]]["status"] == "merged" and status[pune_again["id"]]["superseded_by"] == pune["id"]
    assert status[pune["id"]]["merged_from"][0]["content"] == "Omar lives in Pune city"
    assert status[learned_team["id"]]["status"] == "superseded"               # what the user said wins
    assert status[told_team["id"]]["status"] == "active"
    assert status[old_boss["id"]]["status"] == "superseded"                   # the newer statement wins
    assert status[new_boss["id"]]["status"] == "active"
    assert status[vim["id"]]["status"] == status[vscode["id"]]["status"] == "needs_review"   # the user decides
    assert status[trip["id"]]["status"] == "expired"
    assert status[guess["id"]]["status"] == "stale"
    assert [sorted(pair) for pair in report["needs_review"]] == [sorted([vim["id"], vscode["id"]])]
    usable = {m["content"] for m in omar.client.get("/api/v2/memories?usable=true").json()}
    assert usable == {"Omar lives in Pune", "Omar's team has 9 people", "Omar reports to Priya"}
    why = omar.client.get(f"/api/v2/memories/{learned_team['id']}/why").json()["answer"]
    assert "Replaced by: \"Omar's team has 9 people\"" in why and "you told me" in why
    why_vim = omar.client.get(f"/api/v2/memories/{vim['id']}/why").json()["answer"]
    assert 'disagrees with another fact, "Omar edits code in VS Code"' in why_vim


def test_a_fact_a_document_contradicts_is_flagged(make_llm, tmp_path):
    docs = tmp_path / "files" / "docs"
    docs.mkdir(parents=True)
    (docs / "team.md").write_text("# Team\n\nThe Beacon team led by Omar has 12 people.\n", encoding="utf-8")
    api = make_llm(knowledge_models=FakeModels(), workspaces={"docs": docs})
    api.services.knowledge.add_source("docs", "docs")
    job, _ = api.services.knowledge.index("docs")
    api.services.jobs.run_due()
    fact = memory(api, "Omar leads a Beacon team of 9 people.")
    report = api.services.memories.tidy()
    assert report["documents_checked"] and report["document_flags"] == [{"memory": fact["id"], "where": "docs/team.md"}]
    saved = api.services.memories.get(fact["id"])
    assert saved["status"] == "needs_review"
    why = api.client.get(f"/api/v2/memories/{fact['id']}/why").json()["answer"]
    assert 'docs/team.md says "The Beacon team led by Omar has 12 people."' in why
    # the user confirms the fact: it is used again, and the same document does not flag it again
    confirmed = api.client.post(f"/api/v2/memories/{fact['id']}/confirm").json()
    assert confirmed["status"] == "active" and confirmed["confidence"] == 1.0
    assert api.services.memories.tidy()["document_flags"] == []


def test_forget_for_good_leaves_nothing_and_is_never_learned_again(omar):
    added = omar.client.post("/api/v2/memories", json={"content": "Omar is applying for a job at Initech"}).json()
    chat(omar, "Morning")                                                   # the fact goes into a prompt
    requests = omar.services.store.db
    with requests.session() as session:
        before = session.execute(text("SELECT count(*) FROM llm_requests WHERE input LIKE '%Initech%'")).scalar()
    assert before >= 1
    gone = omar.client.delete(f"/api/v2/memories/{added['id']}", params={"forever": "true"}).json()
    assert gone["forgotten"] == "for good" and gone["model_requests_cleaned"] >= 1
    assert omar.client.get(f"/api/v2/memories/{added['id']}/why").status_code == 404
    with requests.session() as session:
        assert session.execute(text("SELECT count(*) FROM memories WHERE id = :i"), {"i": added["id"]}).scalar() == 0
        assert session.execute(text("SELECT count(*) FROM record_history WHERE entity_id = :i"),
                               {"i": added["id"]}).scalar() == 0
        assert session.execute(text("SELECT count(*) FROM llm_requests WHERE input LIKE '%Initech%'")).scalar() == 0
    # it comes up again in a conversation: it is not learned again
    omar.brain.on("memory_learn", {"facts": [{"content": "Omar is applying for a job at Initech", "category": "fact",
                                              "quote": "applying at Initech", "stated": True}]})
    reply = chat(omar, "I am applying at Initech, remember?")
    report = learn_now(omar, reply["conversation_id"])
    assert report["learned"] == [] and report["skipped"][0]["why"] == "forgotten for good"
    saved, message = omar.services.memories.remember("Omar is applying for a job at Initech", "fact",
                                                     actor="assistant:general")
    assert saved is None and "forget this for good" in message
    # the user may add it back themselves
    assert omar.client.post("/api/v2/memories", json={"content": "Omar is applying for a job at Initech"}).status_code == 201


def test_confirm_and_correct_are_the_users_word(omar):
    fact = memory(omar, "Omar lives in Pune", confidence=0.6)
    fixed = omar.client.patch(f"/api/v2/memories/{fact['id']}", json={"content": "Omar lives in Mumbai"},
                              headers={"If-Match": f'"{fact["version"]}"'})
    assert fixed.status_code == 200, fixed.text
    body = fixed.json()
    assert body["content"] == "Omar lives in Mumbai" and body["confidence"] == 1.0 and body["source"] == "user"
    assert body["confidence_reason"].startswith("you corrected it")
    stale_write = omar.client.patch(f"/api/v2/memories/{fact['id']}", json={"content": "x"},
                                    headers={"If-Match": f'"{fact["version"]}"'})
    assert stale_write.status_code == 409


def test_unsure_and_disputed_facts_stay_out_of_the_prompts(omar):
    memory(omar, "Omar has a dog", confidence=0.3)
    memory(omar, "Omar works from Pune", status="needs_review")
    memory(omar, "Omar's favourite colour is green")
    chat(omar, "Hi")
    prompt = system_prompt_of_last_chat(omar)
    assert "green" in prompt and "dog" not in prompt and "works from Pune" not in prompt


def test_the_assistant_answers_why_with_a_tool(omar):
    memory(omar, "Omar lives in Pune", source_quote="I live in Pune")
    omar.script.add("fake-big", ToolCall("why_do_you_believe", {"text": "Pune"}), "Because you told me.")
    chat(omar, "Why do you think I live in Pune?")
    tool_result = message_text(omar.script.calls[-1]["messages"][-1])
    assert "Where it came from: something you said in a conversation" in tool_result
    assert "I live in Pune" in tool_result


def test_the_remember_tool_keeps_the_users_words(omar):
    omar.script.add("fake-big", ToolCall("remember", {"text": "Prefers meetings after 10", "category": "preference",
                                                       "subject": "meeting time"}), "Noted.")
    reply = chat(omar, "Please remember I prefer meetings after 10")
    saved = omar.client.get("/api/v2/memories").json()[0]
    assert saved["source"] == "assistant:general" and saved["source_quote"] == "Please remember I prefer meetings after 10"
    assert saved["conversation_id"] == reply["conversation_id"] and saved["confidence"] == 0.9
    assert saved["confidence_reason"] == "you asked me to remember it"


def test_nightly_maintenance_tidies_the_memory(omar):
    memory(omar, "Omar is in Goa this week", valid_until=datetime.now(timezone.utc) - timedelta(days=1))
    job, _ = omar.services.jobs.enqueue("maintenance.daily", {})
    omar.services.jobs.run_due()
    assert omar.services.jobs.get(job["id"])["result"]["memory"]["expired"] == 1
