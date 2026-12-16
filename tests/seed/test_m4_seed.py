"""M4 against the real seed data (seed guide, M4 row: inbox/, documents/, phrases/).

Expected behaviour was decided before testing (docs/m4-plan.md, "Seed items used").
Read-only: seed files are only read and uploaded into a temporary workspace.
"""

from datetime import datetime

import pytest

from assistant import ics
from assistant.clock import FakeClock
from assistant.seed import SEED_TIMEZONE, pick, read_json, records_in
from assistant.services.container import build_services
from tests.m4_helpers import V2, ist, wait_until

pytestmark = pytest.mark.seed

PIECE = 64 * 1024
FRIDAY_EVENING = ist(2026, 3, 6, 17, 0)          # Lena sets things up, then closes the laptop
MONDAY_MORNING = ist(2026, 3, 9, 9, 0)           # and opens it again


def upload(api, path, name=None, folder="", interrupt=True, run=True):
    """Send a seed file in pieces like a flaky connection would: one piece is lost, the client
    asks where to go on, and continues. Returns the upload as the API finally reports it."""
    data = path.read_bytes()
    response = api.client.post(f"{V2}/uploads", json={"filename": name or path.name, "size": len(data),
                                                      "workspace": "work", "folder": folder})
    if response.status_code != 201:
        return {"status": "refused_at_start", "reason": response.json()["error"]["message"]}
    upload_id, offset, lost = response.json()["id"], 0, False
    while offset < len(data):
        end = min(len(data), offset + PIECE) - 1
        if interrupt and not lost and offset > 0:
            lost = True                                # this piece never arrives
            offset = api.client.get(f"{V2}/uploads/{upload_id}").json()["next_offset"]
            continue
        answer = api.client.put(f"{V2}/uploads/{upload_id}", content=data[offset:end + 1],
                                headers={"Content-Range": f"bytes {offset}-{end}/{len(data)}"})
        assert answer.status_code == 200, answer.text
        offset = answer.json()["received"]
    if run:
        api.services.jobs.run_due()
    return api.client.get(f"{V2}/uploads/{upload_id}").json()


@pytest.fixture
def m4_api(make_api):
    return make_api(max_request_kb=64)


# ---------------- documents/misc: files that are not what they claim ----------------

def test_awkward_files_in_misc_get_the_answer_decided_in_advance(m4_api, seed_dir):
    misc = seed_dir / "documents" / "misc"
    results = {path.name: upload(m4_api, path) for path in sorted(misc.iterdir()) if path.is_file()}
    print("\n" + "\n".join(f"  {name:28} {r['status']:16} {r.get('reason') or r.get('notes')}"
                           for name, r in results.items()))

    broken = results["broken-report.pdf"]
    assert broken["status"] == "rejected" and broken["reason"].startswith("damaged or")
    empty = results["empty.txt"]
    assert empty["status"] == "rejected" and empty["reason"].startswith("the file is empty")
    unsupported = results["unsupported-data.xyz"]
    assert unsupported["status"] == "refused_at_start" and "unsupported type .xyz" in unsupported["reason"]
    receipt = results["scanned-receipt.png"]
    head = (misc / "scanned-receipt.png").read_bytes()[:8]
    if head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):    # really a picture
        assert receipt["status"] == "stored" and any("no OCR" in n for n in receipt["notes"])
    else:                                                        # a "png" that is no picture at all
        assert receipt["status"] == "rejected" and receipt["reason"].startswith("named .png")
    assert not [p for p in m4_api.workspace.iterdir() if p.name in ("broken-report.pdf", "empty.txt")]


def test_every_normal_document_arrives_byte_for_byte_despite_a_lost_piece(m4_api, seed_dir):
    documents = seed_dir / "documents"
    paths = [p for p in sorted(documents.rglob("*")) if p.is_file() and "misc" not in p.relative_to(documents).parts]
    if not paths:
        pytest.skip("no documents in the seed folder")
    problems = []
    for index, path in enumerate(paths):
        folder = f"doc-{index}"                                   # same names exist in several folders
        (m4_api.workspace / folder).mkdir()
        result = upload(m4_api, path, folder=folder)
        relative = path.relative_to(documents).as_posix()
        if result["status"] != "stored":
            problems.append(f"{relative}: {result['status']} - {result.get('reason')}")
        elif (m4_api.workspace / result["stored_path"]).read_bytes() != path.read_bytes():
            problems.append(f"{relative}: stored copy differs")
    print(f"\n{len(paths) - len(problems)}/{len(paths)} documents stored byte-for-byte")
    assert problems == [], "\n".join(problems)


# ---------------- inbox/ arrives while a long import runs ----------------

def test_inbox_items_arrive_while_the_partner_calendar_imports(make_api, seed_dir):
    api = make_api(max_request_kb=64, job_workers=2)
    source = seed_dir / "calendar" / "partner-calendar-export.ics"
    (api.workspace / source.name).write_bytes(source.read_bytes())
    events, _ = ics.parse_ics(source.read_text(encoding="utf-8-sig"), SEED_TIMEZONE)
    pace = min(1000, max(50, 3000 // max(1, len(events))))            # make it last about 3 s
    job = api.client.post(f"{V2}/imports/calendar", json={"workspace": "work", "path": source.name,
                                                          "pace_ms": pace}).json()
    api.services.jobs.start()
    wait_until(lambda: api.services.jobs.get(job["id"])["status"] == "running")
    inbox = [p for p in sorted((seed_dir / "inbox").iterdir()) if p.is_file()]
    (api.workspace / "inbox").mkdir()
    ids = [upload(api, path, folder="inbox", interrupt=False, run=False)["id"] for path in inbox]
    stored = wait_until(lambda: all(api.services.uploads.get(i)["status"] in ("stored", "rejected")
                                    for i in ids) and [api.services.uploads.get(i) for i in ids])
    import_status = api.services.jobs.get(job["id"])["status"]
    wait_until(lambda: api.services.jobs.get(job["id"])["status"] == "succeeded", timeout=60)
    api.services.jobs.stop()
    print(f"\ninbox: {[(u['filename'], u['status']) for u in stored]}; import was {import_status} meanwhile")
    assert all(u["status"] == "stored" for u in stored)
    assert import_status == "running"                     # the user's files did not wait for the import


def test_the_partner_import_can_be_cancelled_and_finished_without_duplicates(api, seed_dir):
    source = seed_dir / "calendar" / "partner-calendar-export.ics"
    (api.workspace / source.name).write_bytes(source.read_bytes())
    events, _ = ics.parse_ics(source.read_text(encoding="utf-8-sig"), SEED_TIMEZONE)
    if len(events) < 2:
        pytest.skip("the partner export has fewer than 2 events: nothing to stop halfway")
    job = api.client.post(f"{V2}/imports/calendar", json={"workspace": "work", "path": source.name,
                                                          "pace_ms": 300}).json()
    api.services.jobs.start()
    wait_until(lambda: (api.services.jobs.get(job["id"])["progress"] or {}).get("done", 0) >= 1)
    api.client.post(f"{V2}/jobs/{job['id']}/cancel")
    stopped = wait_until(lambda: (lambda j: j if j["status"] in ("cancelled", "succeeded") else None)(
        api.services.jobs.get(job["id"])))
    assert stopped["status"] == "cancelled", "the import finished before it could be stopped"
    halfway = len(api.services.store.events.list_items(limit=10_000))
    api.client.post(f"{V2}/jobs/{job['id']}/retry")
    wait_until(lambda: api.services.jobs.get(job["id"])["status"] == "succeeded", timeout=60)
    api.services.jobs.stop()
    final = api.services.jobs.get(job["id"])["result"]
    count = len(api.services.store.events.list_items(limit=10_000))
    print(f"\npartner import: stopped after {halfway} of {len(events)}, then finished: {final}")
    assert halfway < len(events) and count == final["created"] == len(events) - len(final["problems"])


# ---------------- phrases + the weekend away ----------------

def test_reminders_from_the_seed_phrases_each_fire_exactly_once_after_the_weekend(make_api, seed_dir):
    clock = FakeClock(FRIDAY_EVENING)
    api = make_api(clock=clock)
    records = records_in(read_json(seed_dir / "phrases" / "time-phrases.json"), ("phrases", "items", "examples"))
    made, refused = [], []
    for record in records:
        phrase = pick(record, "phrase", "text", "input", "utterance", "expression")
        if not phrase:
            continue
        response = api.client.post(f"{V2}/reminders", json={"title": f"seed: {phrase}", "when": str(phrase)})
        if response.status_code == 201:
            made.append(response.json())
        else:
            assert response.status_code == 422                 # not understood / already past: asks again
            refused.append((phrase, response.json()["error"]["message"]))
    api.client.put(f"{V2}/briefing/schedule", json={"time": "07:30"})
    if not made:
        pytest.skip("no seed phrase gave a future time from Friday evening")

    clock.set(MONDAY_MORNING)                                     # the laptop was shut all weekend
    api.services.jobs.run_due()
    api.services.jobs.run_due()                                   # a second look changes nothing
    build_services(api.holder["settings"], api.services.store, background_hooks=False, clock=clock).jobs.run_due()

    shown = {}
    for note in api.services.store.notifications.list_items(kind="reminder", limit=1000)[0]:
        shown.setdefault(note["schedule_id"], []).append(note)
    lines = []
    for reminder in made:
        due = datetime.fromisoformat(reminder["next_run_at"].replace("Z", "+00:00"))
        fired = shown.get(reminder["id"], [])
        outcome = f"shown once, late by {fired[0]['late_seconds'] // 60} min" if fired else "not yet"
        lines.append(f"  {reminder['title'][6:]!r:42} due {reminder['next_run_local'][:16]} -> {outcome}")
        if due <= MONDAY_MORNING:
            assert len(fired) == 1, reminder                       # exactly once
            if due < MONDAY_MORNING:
                assert fired[0]["late_seconds"] > 0                # and marked late
            else:
                assert fired[0]["late_seconds"] == 0               # due the moment the laptop woke: on time
        else:
            assert fired == [], reminder                           # not before its time
    print("\nseed phrases as reminders (set Fri 17:00 IST, laptop off until Mon 09:00):\n" + "\n".join(lines) +
          ("\n  refused: " + "; ".join(f"{p!r}" for p, _ in refused) if refused else ""))
    briefings = api.services.store.notifications.list_items(kind="briefing")[0]
    assert len(briefings) == 1 and briefings[0]["data"]["missed"]["count"] == 3
