"""M3 demonstration: Aisha's story, against the real API code, in a temporary folder.

    python scripts/demo_m3.py

Nothing leaves the machine and your own data/ is not touched: the API runs in memory (FastAPI's
test client) on a fresh database in a temp folder, with a small workspace and a hook script.
"""

import json
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from assistant import observability
from assistant.api import create_app
from assistant.services.container import build_services
from assistant.settings import Settings
from assistant.storage import open_store

TOKEN = "demo-token-0123456789abcdef"
V2 = "/api/v2"


def show(step, response):
    body = response.json()
    text = json.dumps(body, ensure_ascii=False)
    print(f"\n== {step}\n   {response.status_code}  {text[:220]}{'...' if len(text) > 220 else ''}")
    return body


def main() -> None:
    root = Path(tempfile.mkdtemp(prefix="assistant-demo-m3-"))
    work, accountant = root / "files" / "workspace", root / "files" / "accountant"
    work.mkdir(parents=True)
    accountant.mkdir(parents=True)
    (work / "plan.md").write_text("Q2 plan", encoding="utf-8")
    (accountant / "tax.csv").write_text("private numbers", encoding="utf-8")
    hook_script, heard = root / "on_done.py", root / "heard.txt"
    hook_script.write_text("import json,sys\nopen(sys.argv[1],'a').write(json.load(sys.stdin)['event']+'\\n')\n")

    settings = Settings(data_dir=root / "data", workspaces={"work": work}, rate_limit_per_minute=600,
                        hooks=[{"name": "on-done", "events": ["task.completed"],
                                "command": [sys.executable, str(hook_script), str(heard)]}])
    observability.start_run(settings.runs_dir, command="demo_m3")
    store = open_store(settings.db_path, settings.backups_dir)
    services = build_services(settings, store, background_hooks=False)
    client = TestClient(create_app(services, lambda: settings, TOKEN), base_url="http://127.0.0.1",
                        headers={"Authorization": f"Bearer {TOKEN}"})
    try:
        print(f"Demo folder: {root}")
        show("No token -> refused", client.get(f"{V2}/tasks", headers={"Authorization": ""}))

        key = {"Idempotency-Key": "calendar-import-row-1"}
        body = {"title": "Weekly sync", "start_at": "2026-03-02T10:00:00-05:00", "end_at": "2026-03-02T11:00:00-05:00",
                "timezone": "America/New_York", "recurrence": "FREQ=WEEKLY;BYDAY=MO;COUNT=5"}
        event = show("Aisha's script imports a weekly meeting", client.post(f"{V2}/events", json=body, headers=key))
        again = client.post(f"{V2}/events", json=body, headers=key)
        print(f"   script restarted, same row sent again -> {again.status_code}, "
              f"replayed={again.headers.get('idempotent-replayed')}, same id={again.json()['id'] == event['id']}")
        show("A malformed row (end before start) -> clear error",
             client.post(f"{V2}/events", json={**body, "end_at": "2026-03-02T09:00:00-05:00"}))

        show("The meeting moves for one week only (16 March -> 17 March)",
             client.put(f"{V2}/events/{event['id']}/occurrences/2026-03-16T10:00", headers={"If-Match": '"1"'},
                        json={"start_at": "2026-03-17T10:00:00-04:00", "end_at": "2026-03-17T11:00:00-04:00"}))
        found = client.get(f"{V2}/events/occurrences", params={"start": "2026-03-01T00:00:00Z",
                                                               "end": "2026-04-01T00:00:00Z"}).json()
        print("   occurrences (local New York time / UTC) - the US clocks changed on 8 March:")
        for o in found:
            print(f"     {o['start_local'][:16]}  {o['start_at'][:16]}Z  {'moved' if o['moved'] else ''}")

        clash = show("She books something at the same real time from India (19:45 IST = 14:15 UTC)",
                     client.post(f"{V2}/events", json={"title": "Dentist", "start_at": "2026-03-09T19:45:00+05:30",
                                                       "end_at": "2026-03-09T20:15:00+05:30"}))
        print(f"   clash hint: {len(clash['clashes'])} overlap(s)")

        task = client.post(f"{V2}/tasks", json={"title": "Send the Q2 plan"}).json()
        client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "edited on the phone"}, headers={"If-Match": '"1"'})
        show("A browser tab open for a week changes the SAME field with old version 1 -> conflict",
             client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "edited in the old tab"},
                          headers={"If-Match": '"1"'}))
        show("...and a DIFFERENT field with old version 1 -> merged",
             client.patch(f"{V2}/tasks/{task['id']}", json={"priority": "high"}, headers={"If-Match": '"1"'}))

        show("A path copied from somewhere she should not have", client.get(
            f"{V2}/files/work/content", params={"path": str(accountant / "tax.csv")}))
        show("...or sneaking out with '..'", client.get(f"{V2}/files/work/content",
                                                         params={"path": "../accountant/tax.csv"}))
        show("Inside her work folder: fine", client.get(f"{V2}/files/work/content", params={"path": "plan.md"}))

        client.post(f"{V2}/tasks/{task['id']}/complete", headers={"If-Match": "*"})
        print(f"\n== Her script reacted to the completed task; it heard: {heard.read_text().split()}")
        old = client.get("/api/v1/tasks")
        print(f"\n== Her old tool still uses /api/v1: {old.status_code}, Deprecation={old.headers['deprecation']}, "
              f"Sunset={old.headers['sunset']}")
        print(f"\n== Cafe wifi: a request addressed to another host -> "
              f"{client.get(f'{V2}/tasks', headers={'Host': 'aisha-laptop.local'}).status_code}"
              " (and `assistant serve` only listens on 127.0.0.1)")
        events = [e for e in observability.read_events(observability.get_recorder().run_dir)
                  if e["event"] == "http.request"]
        print(f"\nEvery request was recorded: {len(events)} entries in "
              f"{observability.get_recorder().run_dir / 'events.jsonl'}")
    finally:
        services.close()
        store.close()


if __name__ == "__main__":
    main()
