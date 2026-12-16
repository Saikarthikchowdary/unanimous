"""M4 demonstration: Lena's week, against the real code, in a temporary folder.

    python scripts/demo_m4.py

Nothing leaves the machine and your own data/ is not touched. A fake clock lets the demo jump
over a weekend in a second; jobs run in real background threads where it matters (the import,
the work limiter), and in the demo's own thread where the order should be easy to follow.
"""

import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from assistant import observability
from assistant.api import create_app
from assistant.clock import FakeClock
from assistant.jobs import JobKind
from assistant.services.container import build_services
from assistant.settings import Settings
from assistant.storage import open_store

TOKEN = "demo-token-0123456789abcdef"
V2 = "/api/v2"
IST = ZoneInfo("Asia/Kolkata")


def step(title):
    print(f"\n== {title}")


def short(body, limit=200):
    text = json.dumps(body, ensure_ascii=False, default=str)
    return text[:limit] + ("..." if len(text) > limit else "")


def wait_for(condition, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise SystemExit("demo: something did not happen in time")


def calendar(count):
    lines = ["BEGIN:VCALENDAR"]
    for n in range(count):
        lines += ["BEGIN:VEVENT", f"UID:demo-{n}", f"SUMMARY:Partner session {n}",
                  f"DTSTART:202603{10 + n // 8:02d}T{8 + n % 8:02d}0000Z",
                  f"DTEND:202603{10 + n // 8:02d}T{8 + n % 8:02d}3000Z", "END:VEVENT"]
    return "\r\n".join(lines + ["END:VCALENDAR", ""])


def main() -> None:
    root = Path(tempfile.mkdtemp(prefix="assistant-demo-m4-"))
    work = root / "files" / "workspace"
    work.mkdir(parents=True)
    clock = FakeClock(datetime(2026, 3, 6, 16, 0, tzinfo=IST))           # Friday afternoon
    holder = {"settings": Settings(data_dir=root / "data", workspaces={"work": work}, max_request_kb=64,
                                   job_workers=2, rate_limit_per_minute=10_000)}
    observability.start_run(holder["settings"].runs_dir, command="demo_m4")
    store = open_store(holder["settings"].db_path, holder["settings"].backups_dir)
    services = build_services(holder["settings"], store, background_hooks=False, clock=clock,
                              settings_provider=lambda: holder["settings"])
    app = create_app(services, lambda: holder["settings"], TOKEN)
    client = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})
    try:
        print(f"Demo folder: {root}")

        step("Lena asks for a long answer, watches it appear, and closes the window halfway")
        with client.websocket_connect(f"{V2}/ws", headers={"Host": "127.0.0.1"}) as ws:
            ws.receive_json()
            ws.send_json({"type": "stream", "id": "a1", "source": "briefing", "params": {"pace_ms": 40}})
            words = [ws.receive_json()["text"] for _ in range(6)]
            print("   arrived so far: " + "".join(words).replace("\n", " / "))
            ws.send_json({"type": "stop", "id": "a1"})
            while (message := ws.receive_json())["type"] == "chunk":
                pass
            print(f"   she stops it -> {message}")
        closed = [e for e in observability.read_events(observability.get_recorder().run_dir)
                  if e["event"] == "stream.producer_closed"]
        print(f"   the producer really stopped after {closed[-1]['details']['produced']} words (recorded)")

        step("She drops a large file in on a flaky connection")
        data = b"%PDF-1.7\n" + bytes(range(256)) * 800 + b"\n%%EOF\n"
        upload = client.post(f"{V2}/uploads", json={"filename": "board-pack.pdf", "size": len(data),
                                                    "workspace": "work"}).json()
        piece = upload["max_chunk_bytes"]
        client.put(f"{V2}/uploads/{upload['id']}", content=data[:piece],
                   headers={"Content-Range": f"bytes 0-{piece - 1}/{len(data)}"})
        lost = client.put(f"{V2}/uploads/{upload['id']}", content=data[2 * piece:3 * piece],
                          headers={"Content-Range": f"bytes {2 * piece}-{3 * piece - 1}/{len(data)}"})
        print(f"   a piece arrives out of order -> {lost.status_code} {lost.json()['error']['message']}")
        offset = client.get(f"{V2}/uploads/{upload['id']}").json()["next_offset"]
        print(f"   she asks where to go on -> next_offset {offset}")
        while offset < len(data):
            end = min(len(data), offset + piece) - 1
            offset = client.put(f"{V2}/uploads/{upload['id']}", content=data[offset:end + 1],
                                headers={"Content-Range": f"bytes {offset}-{end}/{len(data)}"}).json()["received"]

        step("...then a file that is not what it claims to be, and keeps working while both are checked")
        fake = b"MZ\x90\x00 this is really a program"
        bad = client.post(f"{V2}/uploads", json={"filename": "invoice.pdf", "size": len(fake),
                                                 "workspace": "work"}).json()
        client.put(f"{V2}/uploads/{bad['id']}", content=fake,
                   headers={"Content-Range": f"bytes 0-{len(fake) - 1}/{len(fake)}"})
        client.post(f"{V2}/tasks", json={"title": "Reply to Vikram"})        # she keeps working
        services.jobs.run_due()
        for item in (upload, bad):
            result = client.get(f"{V2}/uploads/{item['id']}").json()
            print(f"   {result['filename']:16} -> {result['status']:8} {result['reason'] or result['stored_path']}")
        print(f"   identical copy in the workspace: {(work / 'board-pack.pdf').read_bytes() == data}")

        step("A long import she can cancel, and finish later without duplicates")
        (work / "partner.ics").write_text(calendar(40), encoding="utf-8")
        job = client.post(f"{V2}/imports/calendar", json={"workspace": "work", "path": "partner.ics",
                                                          "pace_ms": 20}).json()
        services.jobs.start()
        wait_for(lambda: (services.jobs.get(job["id"])["progress"] or {}).get("done", 0) >= 12)
        client.post(f"{V2}/jobs/{job['id']}/cancel")
        wait_for(lambda: services.jobs.get(job["id"])["status"] == "cancelled")
        print(f"   cancelled: {services.jobs.get(job['id'])['result']['message']}")
        client.post(f"{V2}/jobs/{job['id']}/retry")
        wait_for(lambda: services.jobs.get(job["id"])["status"] == "succeeded")
        services.jobs.stop()
        result = services.jobs.get(job["id"])["result"]
        print(f"   retried: resumed and finished -> created {result['created']}, total events in the calendar: "
              f"{len(store.events.list_items(limit=1000))}")

        step("Friday: a reminder for early Monday, a repeating one, and a morning briefing")
        r1 = client.post(f"{V2}/reminders", json={"title": "Prepare stand-up", "when": "Monday at 7am"}).json()
        r2 = client.post(f"{V2}/reminders", json={"title": "Take vitamins", "at": "2026-03-07T08:00:00+05:30",
                                                  "repeat": "FREQ=DAILY", "floating": True}).json()
        brief = client.put(f"{V2}/briefing/schedule", json={"time": "07:30"}).json()
        services.schedules.ensure_maintenance()
        for item in (r1, r2, brief):
            print(f"   {item['title']:18} next {item['next_run_local']}  floating={item['floating']}")

        step("One job keeps failing for a reason she cannot see")

        def sync_drive(ctx):
            raise RuntimeError("the shared drive \\\\nas\\team is not reachable")

        services.jobs.registry.add(JobKind("drive.sync", sync_drive, "sync the team drive", max_attempts=3))
        failing, _ = services.jobs.enqueue("drive.sync", {})

        step("She shuts the laptop on Friday; it wakes up on Monday 09:00 having missed things")
        print("   (travelling abroad and clock changes: tests/test_scheduler.py, docs/m4-design.md)")
        clock.set(datetime(2026, 3, 9, 9, 0, tzinfo=IST))
        for _ in range(4):                                  # the failing job's retries come due over time
            services.jobs.run_due()
            current = services.jobs.get(failing["id"])
            if current["status"] == "queued":
                clock.set(current["run_at"])
        notes = client.get(f"{V2}/notifications").json()["items"]
        for note in reversed(notes):
            first_line = note["body"].split("\n")[0][:90]
            print(f"   [{note['kind']:9}] {note['title'][:55]:55} {first_line}")
        dropped = client.get(f"{V2}/jobs", params={"status": "dropped"}).json()["items"]
        print(f"   dropped on purpose: {dropped[0]['note']}")

        step("The briefing waiting for her")
        briefing = [n for n in notes if n["kind"] == "briefing"][0]
        print("   " + briefing["body"].replace("\n", "\n   "))

        step("One screen shows what everything is doing (GET /activity, then the live feed)")
        view = client.get(f"{V2}/activity").json()
        print(f"   jobs: {view['jobs']['counts']}")
        print(f"   failing: {[(j['kind'], j['note']) for j in view['jobs']['failing']]}")
        print(f"   next scheduled: {[(s['title'], s['next_run_local'][:16]) for s in view['schedules']]}")
        print(f"   unread notifications: {view['notifications']['unread']}; feed position seq={view['seq']}")
        feed = client.get(f"{V2}/feed", params={"after": view["seq"] - 5, "max_events": 5}).text
        print("   last feed messages: " + ", ".join(line[7:] for line in feed.split("\n") if line.startswith("event: ")))

        step("Why did it fail? Every attempt is kept")
        for attempt in client.get(f"{V2}/jobs/{failing['id']}").json()["attempt_log"]:
            print(f"   attempt {attempt['attempt']}: {attempt['outcome']:6} {attempt['error']}")
        print(f"\nRecorded events are in {observability.get_recorder().run_dir}")
    finally:
        services.close()
        store.close()


if __name__ == "__main__":
    sys.exit(main())
