"""M5 assistants, through Diego's mornings - with scripted models (no live model).

Diego: prefers short answers; moves a meeting; says "the report" when three things match; changes his
mind; "never schedule anything on Fridays" early in a long conversation; reads yesterday's chat on a
train; restarts and carries on; a teammate rewrites the prompt; month-end costs.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import SystemMessage, ToolMessage

from assistant.assistants import context, rules
from assistant.cli import main
from assistant.clock import FakeClock
from assistant.llm.fake import Fail, ToolCall
from tests.test_streaming import connect, sse_messages

IST = ZoneInfo("Asia/Kolkata")
MONDAY_9AM = datetime(2026, 3, 2, 9, 0, tzinfo=IST)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 3, day, hour, minute, tzinfo=IST)


@pytest.fixture
def diego(make_llm):
    api = make_llm(clock=FakeClock(MONDAY_9AM), llm_summary_model="fake-small")
    calendar = api.services.calendar
    api.events = {}
    for key, title, start in (("standup", "Standup with Priya", at(3, 11)),
                              ("r1", "Alpha status report review", at(3, 14)),
                              ("r2", "Beacon report walkthrough", at(4, 10)),
                              ("r3", "Report writing block", at(5, 9))):
        api.events[key] = calendar.create({"title": title, "start_at": start, "end_at": start + timedelta(minutes=30),
                                           "timezone": "Asia/Kolkata"})
    return api


def chat(api, assistant: str, message: str, conversation_id: str | None = None, **extra) -> dict:
    response = api.client.post(f"/api/v2/assistants/{assistant}/chat",
                               json={"message": message, "conversation_id": conversation_id, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def last_system_prompt(api) -> str:
    return next(m.content for m in api.script.calls[-1]["messages"] if isinstance(m, SystemMessage))


def last_tool_result(api) -> str:
    return [m.content for m in api.script.calls[-1]["messages"] if isinstance(m, ToolMessage)][-1]


def test_a_preference_said_once_is_followed_by_every_assistant(diego):
    diego.script.add("fake-big", ToolCall("remember", {"text": "Prefers short answers", "category": "preference"}),
                     "Noted.")
    first = chat(diego, "personal", "I prefer short answers, please.")
    assert first["actions"][0]["summary"] == "remembered (preference): Prefers short answers"
    [memory] = diego.client.get("/api/v2/memories?category=preference").json()
    assert memory["source"] == "assistant:personal"

    diego.script.add("fake-big", "Two meetings today.")
    chat(diego, "calendar", "What do I have tomorrow?")             # another assistant, another conversation
    assert "- Prefers short answers" in last_system_prompt(diego)


def test_moving_a_meeting_goes_through_the_calendar_service(diego):
    diego.script.add("fake-big", ToolCall("move_event", {"event": "standup", "new_start": "2026-03-03T15:00"}),
                     "Moved standup to 3 pm.")
    answer = chat(diego, "calendar", "Move my standup tomorrow to 3pm")
    event = diego.services.calendar.get(diego.events["standup"]["id"])
    assert event["start_at"] == at(3, 15) and event["end_at"] == at(3, 15, 30)     # same length
    assert diego.services.calendar.history(event["id"])[-1]["actor"] == "assistant:calendar"
    assert answer["actions"][0]["summary"].startswith("moved 'Standup with Priya' from Tue 03 Mar 2026 11:00")
    assert answer["reply"] == "Moved standup to 3 pm." and answer["model_calls"] == 2


def test_the_report_with_three_matches_is_ambiguous_and_nothing_changes(diego):
    diego.script.add("fake-big", ToolCall("move_event", {"event": "the report", "new_start": "2026-03-04T16:00"}),
                     "Which report: the Alpha review, the Beacon walkthrough or the writing block?")
    chat(diego, "calendar", "Push the report to Wednesday 4pm")
    result = last_tool_result(diego)
    assert result.startswith("AMBIGUOUS: 3 events match 'the report'")
    assert "Ask the user which one they mean" in result
    for key in ("r1", "r2", "r3"):
        assert diego.services.calendar.get(diego.events[key]["id"])["version"] == 1        # untouched


def test_never_on_fridays_holds_after_the_sentence_was_shortened_away_and_after_a_restart(diego, make_llm):
    diego.settings(llm_context_tokens=400)
    diego.script.add("fake-big", ToolCall("remember", {"text": "Never schedule anything on Fridays",
                                                       "category": "scheduling_rule"}), "Got it: Fridays stay free.")
    first = chat(diego, "calendar", "Remember: never schedule anything on Fridays. I need them for deep work.")
    conversation = first["conversation_id"]
    for n in range(8):                                  # a long morning of planning
        chat(diego, "calendar", f"Let us go through item {n} of the week plan. " + "Some detail. " * 30,
             conversation)

    diego.script.add("fake-big", ToolCall("create_event", {"title": "Vendor call", "start": "2026-03-06T10:00"}),
                     "Friday is blocked by your rule; shall I make an exception?")
    blocked = chat(diego, "calendar", "Book the vendor call on Friday at 10", conversation)
    assert last_tool_result(diego).startswith("BLOCKED: Fri 06 Mar 2026 10:00 breaks the user's rule: "
                                              "'Never schedule anything on Fridays'")
    assert blocked["actions"] == []
    assert not [e for e in diego.services.calendar.list_items() if e["title"] == "Vendor call"]
    system = last_system_prompt(diego)
    sent = [m.content for m in diego.script.calls[-1]["messages"][1:]]
    assert not any("deep work" in text for text in sent)                    # the first turn was shortened away
    assert "Remember: never schedule anything on Fridays." in system        # ...but the user's own words stay
    assert "# Earlier in this conversation (summary)" in system
    assert blocked["context"]["dropped_messages"] > 0

    restarted = make_llm(clock=FakeClock(MONDAY_9AM), llm_summary_model="fake-small")   # a restart
    restarted.script.add("fake-big", ToolCall("create_event", {"title": "Vendor call", "start": "2026-03-06T10:00",
                                                               "override_rule": True}), "Booked, as an exception.")
    chat(restarted, "calendar", "Yes, make an exception this once.", conversation)
    assert [e["title"] for e in restarted.services.calendar.list_items() if e["title"] == "Vendor call"]


def test_changing_his_mind_is_undone_even_after_a_restart(diego, make_llm):
    diego.script.add("fake-big", ToolCall("move_event", {"event": "standup", "new_start": "2026-03-03T15:00"}),
                     "Moved.")
    conversation = chat(diego, "calendar", "Move standup to 3")["conversation_id"]

    restarted = make_llm(clock=FakeClock(MONDAY_9AM))
    restarted.script.add("fake-big", ToolCall("undo_last_change", {}), "Back at 11.")
    answer = chat(restarted, "calendar", "Actually no, leave it where it was.", conversation)
    assert answer["actions"][0]["summary"].startswith("undid: moved 'Standup with Priya'")
    event = restarted.services.calendar.get(diego.events["standup"]["id"])
    assert event["start_at"] == at(3, 11)
    sent = [m.content for m in restarted.script.calls[0]["messages"]]
    assert "Move standup to 3" in sent                                       # yesterday's turn is there
    assert any("[done: moved 'Standup with Priya'" in text for text in sent)  # ...and what was done

    restarted.script.add("fake-big", ToolCall("undo_last_change", {}), "Moved again.")
    chat(restarted, "calendar", "Hmm, no, 3 was right.", conversation)       # undoing the undo
    assert restarted.services.calendar.get(event["id"])["start_at"] == at(3, 15)


def test_the_task_assistant_works_through_the_task_service(diego):
    diego.script.add("fake-big", ToolCall("create_task", {"title": "Send Beacon report", "due": "2026-03-04T17:00",
                                                          "priority": "high"}), "Added.")
    conversation = chat(diego, "tasks", "Remind me to send the Beacon report by Wednesday 5pm")["conversation_id"]
    [task] = diego.services.tasks.list_items()
    assert task["due_at"] == at(4, 17) and task["priority"] == "high"
    diego.script.add("fake-big", ToolCall("complete_task", {"task": "beacon report"}), "Done.")
    chat(diego, "tasks", "Sent it.", conversation)
    done = diego.services.tasks.get(task["id"])
    assert done["status"] == "done" and done["completed_at"] is not None
    assert {h["actor"] for h in diego.services.tasks.history(task["id"])} == {"assistant:tasks"}


def test_the_general_chatbot_cannot_change_data(diego):
    diego.script.add("fake-big", ToolCall("move_event", {"event": "standup", "new_start": "2026-03-03T15:00"}),
                     "I can't move events; the calendar assistant can.")
    answer = chat(diego, "general", "move my standup")
    first = diego.services.store.llm.request(answer["request_ids"][0])
    assert first["tries"][0]["error_kind"] == "bad_response"            # not one of its tools: refused
    assert diego.services.calendar.get(diego.events["standup"]["id"])["version"] == 1


def test_a_long_conversation_is_summarised_once_then_extended_not_redone(diego):
    diego.settings(llm_context_tokens=300)
    conversation = chat(diego, "general", "Hi! " + "Planning the week. " * 20)["conversation_id"]
    for n in range(4):
        chat(diego, "general", f"Point {n}. " + "More planning detail. " * 20, conversation)
    summaries = diego.services.store.llm.list_requests(conversation_id=conversation)
    summary_calls = [r for r in summaries if r["purpose"] == "summary"]
    assert summary_calls and all(r["final_model"] == "fake-small" for r in summary_calls)
    assert summary_calls[0]["model_reason"] == "the summary model (llm_summary_model)"
    saved = diego.services.store.llm.summary(conversation)
    assert saved["messages_covered"] > 0
    later = [c for c in diego.script.calls if c["model"] == "fake-small"]
    assert any("Earlier summary:" in c["messages"][1].content for c in later[1:])    # extended
    before = len(summary_calls)
    diego.settings(llm_context_tokens=100_000)                                         # everything fits now
    chat(diego, "general", "And finally?", conversation)
    after = [r for r in diego.services.store.llm.list_requests(conversation_id=conversation)
             if r["purpose"] == "summary"]
    assert len(after) == before


def test_when_no_model_answers_the_message_is_kept_and_sending_it_again_is_not_a_duplicate(diego):
    for model in ("fake-big", "fake-mid", "fake-small"):
        diego.script.add(model, *[Fail("connection")] * 3)
    failed = diego.client.post("/api/v2/assistants/general/chat", json={"message": "Morning! Anything urgent?"})
    assert failed.status_code == 503
    conversation = failed.json()["error"]["details"]["conversation_id"]
    assert "are you offline?" in failed.json()["error"]["message"]
    diego.script.add("fake-big", "Nothing urgent.")
    chat(diego, "general", "Morning! Anything urgent?", conversation)
    messages = diego.client.get(f"/api/v2/conversations/{conversation}").json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]


def test_on_a_train_yesterdays_conversation_is_readable_without_any_model(diego, tmp_path, capsys):
    diego.script.add("fake-big", ToolCall("move_event", {"event": "standup", "new_start": "2026-03-03T15:00"}),
                     "Moved.")
    conversation = chat(diego, "calendar", "Move standup to 3")["conversation_id"]
    calls = len(diego.script.calls)
    for model in ("fake-big", "fake-mid", "fake-small"):
        diego.script.add(model, *[Fail("connection")] * 30)                     # no signal
    shown = diego.client.get(f"/api/v2/conversations/{conversation}").json()
    assert [m["content"] for m in shown["messages"]] == ["Move standup to 3", "Moved."]
    reply = shown["messages"][1]
    assert reply["data"]["actions"][0]["summary"].startswith("moved 'Standup with Priya'")
    assert reply["data"]["model"] == "fake-big" and reply["data"]["cost_usd"]
    assert diego.client.get("/api/v2/conversations").json()[0]["id"] == conversation
    assert len(diego.script.calls) == calls                                      # no model was asked

    config = tmp_path / "config.toml"
    config.write_text(f"data_dir = '{(tmp_path / 'data').as_posix()}'\n", encoding="utf-8")
    assert main(["--config", str(config), "--env-file", str(tmp_path / "x.env"), "history", conversation]) == 0
    assert "done: moved 'Standup with Priya'" in capsys.readouterr().out


def test_which_model_answered_and_why(diego):
    diego.script.add("fake-big", Fail("rate_limit"), Fail("rate_limit"), Fail("rate_limit"))
    diego.script.add("fake-mid", "Here you go.")
    answer = chat(diego, "general", "Summarise my week")
    assert answer["model"] == "fake-mid" and answer["fallback_used"] is True
    request = diego.client.get(f"/api/v2/llm/requests/{answer['request_ids'][0]}").json()
    assert request["final_model"] == "fake-mid" and request["model_reason"] == "the default model"
    assert [t["reason"] for t in request["tries"]] == [
        "the default model", "retry 1 after rate_limit", "retry 2 after rate_limit",
        "fallback after rate_limit on fake-big"]
    assert request["input"]["messages"][-1]["content"] == "Summarise my week"
    assert request["output"]["content"] == "Here you go."


def test_a_new_prompt_wording_can_be_compared_with_the_old_one(diego):
    """A teammate rewrites the wording; thumbs up/down and cost are counted per version."""
    diego.script.add("fake-big", "A long, rambling answer about your day.")
    old = chat(diego, "general", "How is my day?")
    diego.client.post(f"/api/v2/messages/{old['message_id']}/feedback",
                      json={"rating": "down", "comment": "too long"})

    prompts = diego.root / "data" / "prompts"
    prompts.mkdir(parents=True)
    (prompts / "general.md").write_text("You are a helpful assistant. Answer in at most two sentences.",
                                        encoding="utf-8")
    diego.script.add("fake-big", "Three meetings, nothing urgent.")
    new = chat(diego, "general", "How is my day?")
    assert new["prompt_version"] != old["prompt_version"]
    diego.client.post(f"/api/v2/messages/{new['message_id']}/feedback", json={"rating": "up"})

    versions = {v["prompt_version"]: v for v in
                diego.client.get("/api/v2/assistants/prompts?assistant=general&include_text=true").json()}
    assert (versions[old["prompt_version"]]["thumbs_down"], versions[old["prompt_version"]]["thumbs_up"]) == (1, 0)
    assert versions[old["prompt_version"]]["comments"] == [{"rating": "down", "comment": "too long"}]
    assert (versions[new["prompt_version"]]["thumbs_up"], versions[new["prompt_version"]]["share_up"]) == (1, 1.0)
    assert "at most two sentences" in versions[new["prompt_version"]]["text"]
    assert float(versions[new["prompt_version"]]["cost_per_turn_usd"]) > 0
    by_version = diego.client.get("/api/v2/llm/usage?group_by=prompt_version").json()["groups"]
    assert {g["prompt_version"] for g in by_version} == {old["prompt_version"], new["prompt_version"]}
    assert diego.client.post(f"/api/v2/messages/{old['message_id']}/feedback",
                             json={"rating": "meh"}).status_code == 422


def test_a_reply_can_be_streamed_over_sse(diego):
    diego.script.add("fake-big", "You have three meetings tomorrow.")
    response = diego.client.post("/api/v2/assistants/general/chat/stream", json={"message": "Tomorrow?"})
    events = sse_messages(response.text)
    chunks = [e["data"]["text"] for e in events if e["event"] == "chunk"]
    assert "".join(chunks) == "You have three meetings tomorrow." and len(chunks) == 5
    done = events[-1]
    assert done["event"] == "done" and done["data"]["result"]["reply"] == "You have three meetings tomorrow."


def test_a_failed_stream_says_so_in_the_stream(diego):
    for model in ("fake-big", "fake-mid", "fake-small"):
        diego.script.add(model, *[Fail("overloaded")] * 3)
    events = sse_messages(diego.client.post("/api/v2/assistants/general/chat/stream",
                                            json={"message": "Tomorrow?"}).text)
    assert events[-1]["event"] == "error" and events[-1]["data"]["code"] == "llm_unavailable"


def test_a_reply_can_be_streamed_over_the_websocket(diego):
    diego.script.add("fake-big", "Two meetings.")
    with connect(diego) as ws:                       # the test client sends the token as a header
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "stream", "id": "c1", "source": "chat",
                      "params": {"assistant": "general", "message": "Tomorrow?"}})
        received = []
        while (message := ws.receive_json())["type"] == "chunk":
            received.append(message["text"])
        assert "".join(received) == "Two meetings."
        assert message["type"] == "done" and message["result"]["model"] == "fake-big"


def test_memories_can_be_seen_added_and_forgotten(diego):
    created = diego.client.post("/api/v2/memories", json={"content": "No meetings on Sundays",
                                                          "category": "scheduling_rule"})
    assert created.status_code == 201
    assert diego.client.post("/api/v2/memories", json={"content": "x", "category": "gossip"}).status_code == 422
    memory = created.json()
    assert diego.client.delete(f"/api/v2/memories/{memory['id']}").status_code == 428          # needs If-Match
    assert diego.client.delete(f"/api/v2/memories/{memory['id']}", headers={"If-Match": '"1"'}).status_code == 200
    assert diego.client.get("/api/v2/memories").json() == []


def test_the_assistants_are_listed_with_their_model_and_prompt_version(diego):
    listed = {a["name"]: a for a in diego.client.get("/api/v2/assistants").json()}
    assert set(listed) == {"general", "personal", "calendar", "tasks", "documents", "research", "tables"}
    assert listed["calendar"]["changes_data"] and not listed["general"]["changes_data"]
    assert listed["tasks"]["model"] == "fake-big" and len(listed["tasks"]["prompt_version"]) == 12


# ---------------- the pieces, on their own ----------------

@pytest.mark.parametrize("text, days", [
    ("Never schedule anything on Fridays", {4}),
    ("no meetings on friday or saturday", {4, 5}),
    ("Keep Wednesdays free", {2}),
    ("Fridays are fine now", set()),
    ("I like Mondays", set()),
    ("Don't book anything before 9", set()),
])
def test_scheduling_rules_that_are_understood(text, days):
    assert rules.blocked_days(text) == days


def test_shortening_keeps_whole_turns_and_always_the_newest():
    messages = []
    for n in range(5):
        messages += [{"id": f"u{n}", "role": "user", "content": "x" * 400},
                     {"id": f"a{n}", "role": "assistant", "content": "y" * 400}]
    kept, dropped = context.fit(messages, budget_tokens=300)
    assert [m["id"] for m in kept] == ["u4", "a4"] and len(dropped) == 8
    kept, dropped = context.fit(messages, budget_tokens=10)
    assert [m["id"] for m in kept] == ["u4", "a4"]                     # bigger than the budget, still sent
    assert context.fit(messages, 100_000) == (messages, [])
    lines = context.important_lines([{"role": "user", "content": "Hi there. Please never book 8am calls. Thanks!"}])
    assert lines == ["Please never book 8am calls."]


def test_a_key_pasted_into_the_chat_is_masked_before_it_is_saved_or_sent(diego):
    diego.script.add("fake-big", "Please don't share keys here.")
    pasted = "sk-ant-" + "api03-" + "REALLOOKINGKEY123456"           # built in pieces: no key-shaped text in git
    answer = chat(diego, "general", f"my key is {pasted} can you check it")
    assert answer["warnings"][0]["kind"] == "secret_masked"
    sent = diego.script.calls[-1]["messages"][-1].content
    assert "REALLOOKINGKEY" not in sent and "***" in sent
    stored = diego.client.get(f"/api/v2/conversations/{answer['conversation_id']}").json()["messages"][0]
    assert "REALLOOKINGKEY" not in stored["content"]
