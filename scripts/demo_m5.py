"""M5 demonstration: Diego's mornings, against the real code, with SCRIPTED models.

    python scripts/demo_m5.py

No live model is called and nothing leaves the machine: two pretend providers ("fakeco" with
fake-big and fake-mid, "otherco" with fake-small) answer from a script, priced like real models.
Everything else - the gateway, retries, fallback, records, cost, the assistants, their tools and
the services they change data through - is the real code. Your own data/ is not touched.
"""

import json
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from assistant import observability
from assistant.api import create_app
from assistant.clock import FakeClock
from assistant.llm import keys
from assistant.llm.fake import FAKE_FALLBACK_ORDER, Fail, Odd, Script, ToolCall, install
from assistant.services.container import build_services
from assistant.settings import Settings
from assistant.storage import open_store

TOKEN = "demo-token-0123456789abcdef"
V2 = "/api/v2"
IST = ZoneInfo("Asia/Kolkata")


def step(title):
    print(f"\n== {title}")


def short(body, limit=220):
    text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, default=str)
    return text[:limit] + ("..." if len(text) > limit else "")


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        keys.use_env_file(root / "no.env")                       # never your real .env
        observability.start_run(root / "data" / "runs", command="demo_m5")
        store = open_store(root / "data" / "assistant.db", root / "data" / "backups")
        holder = {"settings": Settings(data_dir=root / "data", llm_fallback_order=FAKE_FALLBACK_ORDER,
                                       llm_summary_model="fake-small", llm_context_tokens=600)}
        waits = []
        services = build_services(holder["settings"], store, background_hooks=False,
                                  clock=FakeClock(datetime(2026, 3, 2, 9, 0, tzinfo=IST)),
                                  settings_provider=lambda: holder["settings"], llm_sleep=waits.append)
        script = Script(default=lambda messages: "OK.")
        install(services, script)
        client = TestClient(create_app(services, lambda: holder["settings"], TOKEN), base_url="http://127.0.0.1",
                            headers={"Authorization": f"Bearer {TOKEN}"})

        def chat(assistant, message, conversation=None):
            response = client.post(f"{V2}/assistants/{assistant}/chat",
                                   json={"message": message, "conversation_id": conversation})
            body = response.json()
            if response.status_code != 200:
                print(f"   Diego: {message}\n   -> {response.status_code} {body['error']['code']}: "
                      f"{short(body['error']['message'], 300)}")
                return body["error"]["details"]
            print(f"   Diego: {message}\n   {assistant}: {body['reply']}   "
                  f"[{body['model']}{', fallback' if body['fallback_used'] else ''}, ${body['cost_usd']}]")
            for action in body["actions"]:
                print(f"      done: {action['summary']}")
            return body

        for title, day, hour in (("Standup with Priya", 3, 11), ("Alpha status report review", 3, 14),
                                 ("Beacon report walkthrough", 4, 10), ("Report writing block", 5, 9)):
            start = datetime(2026, 3, day, hour, tzinfo=IST)
            services.calendar.create({"title": title, "start_at": start, "end_at": start + timedelta(minutes=30),
                                      "timezone": "Asia/Kolkata"})

        step("1. The catalog: models and prices; keys are never shown")
        for model in client.get(f"{V2}/llm/models").json():
            print(f"   {model['id']:<20} {model['provider']:<10} ${model['input_price']}/${model['output_price']} "
                  f"per M  {'ok' if model['available'] else model['problem']}")

        step("2. Diego prefers short answers (remembered, then every assistant follows it)")
        script.add("fake-big", ToolCall("remember", {"text": "Prefers short answers", "category": "preference"}),
                   "Noted - short answers from now on.")
        chat("personal", "I prefer short answers.")

        step("3. Early in a long planning chat: never schedule anything on Fridays")
        script.add("fake-big", ToolCall("remember", {"text": "Never schedule anything on Fridays",
                                                     "category": "scheduling_rule"}), "Got it.")
        plan = chat("calendar", "Remember: never schedule anything on Fridays.")["conversation_id"]
        for n in range(6):
            script.add("fake-big", f"Item {n} noted.")
            client.post(f"{V2}/assistants/calendar/chat", json={"message": f"Week item {n}: " + "details " * 60,
                                                                 "conversation_id": plan})
        print("   (six long planning messages later: the first turns are now summarised by fake-small)")

        step("4. He moves a meeting, then says 'the report' with three matches")
        script.add("fake-big", ToolCall("move_event", {"event": "standup", "new_start": "2026-03-03T15:00"}),
                   "Standup moved to 15:00.")
        chat("calendar", "Move my standup tomorrow to 3pm", plan)
        script.add("fake-big", ToolCall("move_event", {"event": "the report", "new_start": "2026-03-04T16:00"}),
                   "Which one: the Alpha review, the Beacon walkthrough or the writing block?")
        chat("calendar", "And push the report to Wednesday 4pm", plan)
        print("   tool said:", short(next(m.content for m in reversed(script.calls[-1]["messages"])
                                          if m.type == "tool"), 120))

        step("5. He changes his mind")
        script.add("fake-big", ToolCall("undo_last_change", {}), "Standup is back at 11:00.")
        chat("calendar", "Actually, leave standup where it was.", plan)

        step("6. He asks for a Friday meeting: the rule holds although that sentence was shortened away")
        script.add("fake-big", ToolCall("create_event", {"title": "Vendor call", "start": "2026-03-06T10:00"}),
                   "Fridays are blocked by your rule. Make an exception?")
        chat("calendar", "Book the vendor call Friday at 10", plan)

        step("7. An afternoon: slow, then something odd, then a rate limit - and fallback")
        script.add("fake-big", Fail("timeout"), Odd(), Fail("rate_limit", retry_after=5))
        script.add("fake-mid", "Three meetings tomorrow.")
        answer = chat("general", "What's on tomorrow?")
        request = client.get(f"{V2}/llm/requests/{answer['request_ids'][0]}").json()
        for attempt in request["tries"]:
            print(f"      try {attempt['n']}: {attempt['model']:<10} {attempt['status']:<7} "
                  f"{attempt['error_kind'] or '':<13} ${attempt['cost_usd']:<10} ({attempt['reason']})")
        print(f"      waits between tries: {waits} seconds (doubling); no retry left after the rate limit, "
              "so the next model")

        step("8. Another day: his key has run out of credit (the other provider answers)")
        script.add("fake-big", Fail("credit", "Your credit balance is too low"))
        script.add("fake-small", "Nothing urgent today.")
        chat("general", "Anything urgent?")

        step("9. On a train: every model fails, but yesterday's conversation is all there")
        for model in ("fake-big", "fake-mid", "fake-small"):
            script.add(model, *[Fail("connection")] * 3)
        chat("general", "Did I confirm the vendor call?")
        conversation = client.get(f"{V2}/conversations/{plan}").json()
        print(f"   offline read: {len(conversation['messages'])} messages; summary: "
              f"{'yes' if conversation['summary'] else 'no'}; changes recorded:",
              sum(len((m.get('data') or {}).get('actions') or []) for m in conversation["messages"]))

        step("10. A teammate rewrites the general prompt: compare the two wordings")
        script.add("fake-big", "A long and winding answer about your whole day and more.")
        old = chat("general", "How is my day?")
        client.post(f"{V2}/messages/{old['message_id']}/feedback", json={"rating": "down", "comment": "too long"})
        (root / "data" / "prompts").mkdir(parents=True)
        (root / "data" / "prompts" / "general.md").write_text("Answer in at most two sentences.", encoding="utf-8")
        script.add("fake-big", "Three meetings; nothing urgent.")
        new = chat("general", "How is my day?")
        client.post(f"{V2}/messages/{new['message_id']}/feedback", json={"rating": "up"})
        for row in client.get(f"{V2}/assistants/prompts?assistant=general").json():
            print(f"   prompt {row['prompt_version']}: {row.get('replies', 0)} replies, "
                  f"up {row.get('thumbs_up', 0)} / down {row.get('thumbs_down', 0)}, "
                  f"${row.get('cost_per_turn_usd', '0')} per turn")

        step("11. Month end: where did the money go, and why did simple questions cost so much?")
        usage = client.get(f"{V2}/llm/usage?group_by=model").json()
        print(f"   total ${usage['total_cost_usd']}: {usage['requests']} requests, {usage['attempts']} tries, "
              f"{usage['failed_attempts']} failed")
        for row in usage["groups"]:
            print(f"     {row['model']:<12} ${row['cost_usd']}")
        for row in client.get(f"{V2}/llm/usage/explain?limit=2").json()["costliest"]:
            print(f"   ${row['cost_usd']} ({row['assistant']}):")
            for reason in row["why"]:
                print("     -", reason)

        step("12. Changing the default model is checked")
        client.put(f"{V2}/llm/default-model", json={"model": "fake-small"})
        response = client.put(f"{V2}/llm/default-model", json={"model": "fake-big"})
        print(f"   to fake-big: {response.status_code} {short(response.json()['error']['message'], 160)}")
        response = client.put(f"{V2}/llm/default-model", json={"model": "claude-opus-5-5"})
        print(f"   to claude-opus-5-5: {response.status_code} {response.json()['error']['message']}")
        services.close()
        store.close()
        print("\nDone. Nothing left this computer; the temporary folder is removed.")


if __name__ == "__main__":
    main()
