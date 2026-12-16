"""M5 against the real seed data (seed guide, M5 row: conversations/, profile/, feedback-samples.json).

No live model: the assistants talk to scripted models. What is checked is what the GATEWAY and the
ASSISTANT LAYER do with real conversations: resume each one, shorten the long ones without losing
what the user stated, and read the rated replies. Run with -s to see the sentences that were kept
and the reasons people gave for a thumbs down (for a person to check).
"""

import pytest
from langchain_core.messages import SystemMessage

from assistant.assistants import context
from assistant.seed import import_seed, pick, read_json, records_in

pytestmark = pytest.mark.seed

BUDGET = 1500                    # tokens of history per turn: small, so long chats must be shortened
UP = {"up", "thumbs_up", "thumbsup", "positive", "good", "helpful", "1", "true", "+1", "👍"}
DOWN = {"down", "thumbs_down", "thumbsdown", "negative", "bad", "unhelpful", "0", "-1", "false", "👎"}


@pytest.fixture
def seeded(store, seed_dir, make_llm):
    report = import_seed(store, seed_dir)
    assert report.problems == [], "\n".join(report.problems)
    api = make_llm(llm_context_tokens=BUDGET, llm_summary_model="fake-small")
    api.script.default = lambda messages: "Noted."
    return api


def conversations(api) -> list[dict]:
    store = api.services.store
    found = []
    for conversation in store.conversations.list_items(limit=1000):
        messages = store.conversations.messages(conversation["id"])
        found.append({**conversation, "messages": messages, "chars": sum(len(m["content"]) for m in messages)})
    return sorted(found, key=lambda c: c["chars"])


def test_every_seed_conversation_can_be_resumed(seeded, seed_dir):
    """Diego after a restart: each conversation continues from the database, within the budget."""
    found = conversations(seeded)
    assert len(found) == len(list((seed_dir / "conversations").glob("*.json")))
    for conversation in found:
        answer = seeded.client.post("/api/v2/assistants/general/chat",
                                    json={"message": "Where were we?", "conversation_id": conversation["id"]})
        assert answer.status_code == 200, (conversation["title"], answer.text)
        sent = answer.json()["context"]
        assert sent["history_messages"] == len(conversation["messages"]) + 1
        print(f"{conversation['title'][:40]:<40} {len(conversation['messages']):>3} messages, "
              f"{sent['sent_messages']:>3} sent, {sent['dropped_messages']:>3} shortened ({sent['summary']})")


def test_the_long_session_is_shortened_without_losing_what_the_user_stated(seeded):
    """Seed guide: preferences and commitments stated early, which a shortened history must not lose."""
    longest = conversations(seeded)[-1]
    kept, dropped = context.fit(longest["messages"], BUDGET)
    assert dropped, f"the longest seed conversation ({longest['title']}) fits in {BUDGET} tokens; nothing to test"
    stated = context.important_lines(dropped)
    answer = seeded.client.post("/api/v2/assistants/calendar/chat",
                                json={"message": "What did we agree earlier?", "conversation_id": longest["id"]})
    assert answer.status_code == 200
    chat_call = next(c for c in reversed(seeded.script.calls) if c["model"] == "fake-big")
    system = next(m.content for m in chat_call["messages"] if isinstance(m, SystemMessage))
    assert "# Earlier in this conversation (summary)" in system          # older part summarised
    for line in stated:
        assert line in system                                             # the user's own words, kept
    summary = seeded.services.store.llm.summary(longest["id"])
    assert summary and summary["messages_covered"] >= len(dropped)
    print(f"\n{longest['title']}: {len(dropped)} older messages summarised; sentences kept word for word:")
    for line in stated:
        print("  -", line)


def rating_of(record: dict) -> str | None:
    value = pick(record, "rating", "label", "thumbs", "feedback", "vote", "score", "helpful", "verdict")
    if isinstance(value, bool):
        return "up" if value else "down"
    text = str(value).strip().lower() if value is not None else ""
    return "up" if text in UP else "down" if text in DOWN else None


def test_the_rated_replies_can_be_read_as_feedback(seed_dir):
    """feedback-samples.json: 20 assistant replies with a thumbs up or down and a reason (seed guide)."""
    records = records_in(read_json(seed_dir / "feedback-samples.json"), ("samples", "feedback", "items"))
    unreadable = [sorted(r) for r in records if rating_of(r) is None]
    assert not unreadable, f"ratings not understood; keys seen: {unreadable[:3]}"
    ratings = [rating_of(r) for r in records]
    assert len(records) == 20, f"the guide says 20 rated replies; found {len(records)}"
    assert set(ratings) == {"up", "down"}
    print(f"\n{ratings.count('up')} up, {ratings.count('down')} down. Reasons for a thumbs down:")
    for record in records:
        if rating_of(record) == "down":
            print("  -", pick(record, "reason", "comment", "why", "note", "explanation", default="(none)"))
