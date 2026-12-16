"""M4: a long import the user can cancel and later finish (no duplicates), caching that never
shows out-of-date answers, and the one screen that shows what everything is doing."""

from datetime import datetime, timedelta

from assistant.clock import FakeClock
from assistant.storage import open_store
from tests.m4_helpers import V2, ist, recorded, wait_until


def big_calendar(count: int) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0"]
    start = datetime(2026, 3, 10, 9, 0)
    for n in range(count):
        moment = start + timedelta(hours=n)
        lines += ["BEGIN:VEVENT", f"UID:bulk-{n}@partner", f"SUMMARY:Partner meeting {n}",
                  f"DTSTART:{moment:%Y%m%dT%H%M%S}Z", f"DTEND:{moment + timedelta(minutes=30):%Y%m%dT%H%M%S}Z",
                  "END:VEVENT"]
    return "\r\n".join(lines + ["END:VCALENDAR", ""])


def event_count(api) -> int:
    return len(api.services.store.events.list_items(limit=10_000))


# ---------------- the long import ----------------

def test_cancel_a_long_import_halfway_then_finish_it_without_duplicates(api, isolated_run):
    (api.workspace / "partner.ics").write_text(big_calendar(60), encoding="utf-8")
    response = api.client.post(f"{V2}/imports/calendar", json={"workspace": "work", "path": "partner.ics",
                                                               "pace_ms": 15})
    assert response.status_code == 202
    job_id = response.json()["id"]
    api.services.jobs.start()
    wait_until(lambda: (api.services.jobs.get(job_id)["progress"] or {}).get("done", 0) >= 10)
    # meanwhile the user keeps working: the API answers
    assert api.client.post(f"{V2}/tasks", json={"title": "typed during the import"}).status_code == 201
    assert api.client.post(f"{V2}/jobs/{job_id}/cancel").status_code == 202
    stopped = wait_until(lambda: (lambda j: j if j["status"] == "cancelled" else None)(api.services.jobs.get(job_id)))
    done = stopped["result"]["done"]
    assert 10 <= done < 60 and "retry this job" in stopped["result"]["message"]
    assert event_count(api) == done                          # what was done stays; nothing half-done

    assert api.client.post(f"{V2}/jobs/{job_id}/retry").status_code == 200
    finished = wait_until(lambda: (lambda j: j if j["status"] == "succeeded" else None)(api.services.jobs.get(job_id)))
    api.services.jobs.stop()
    assert event_count(api) == 60                            # all of them, each once
    assert finished["result"]["created"] == 60 and finished["result"]["already_there"] == 0
    assert recorded(isolated_run, "import.resumed")[0]["details"]["at_event"] == done

    again = api.client.post(f"{V2}/imports/calendar", json={"workspace": "work", "path": "partner.ics"})
    api.services.jobs.run_due()
    rerun = api.services.jobs.get(again.json()["id"])
    assert rerun["result"]["already_there"] == 60 and event_count(api) == 60


def test_an_import_interrupted_by_a_restart_continues_from_its_checkpoint(make_api):
    clock = FakeClock(ist(2026, 3, 9, 9, 0))
    api = make_api(clock=clock)
    (api.workspace / "partner.ics").write_text(big_calendar(30), encoding="utf-8")
    job, _ = api.services.jobs.enqueue("import.calendar", {"workspace": "work", "path": "partner.ics"})
    store = api.services.store
    # first run: 12 events, then the app was killed (a checkpoint was saved after each event)
    store.jobs.claim("killed-process", clock.now(), 60)
    from assistant import ics
    events, _ = ics.parse_ics(big_calendar(30), "Asia/Kolkata")
    report = {"created": 0, "already_there": 0, "problems": []}
    for uid, values in events[:12]:
        api.services.calendar.import_ics_event(uid, values, report)
    store.jobs.set_progress(job["id"], checkpoint={"next": 12, "report": report})
    clock.advance(minutes=5)
    api.services.jobs.run_due()
    final = api.services.jobs.get(job["id"])
    assert final["status"] == "succeeded" and final["result"]["created"] == 30 and event_count(api) == 30


def test_an_import_of_a_missing_or_broken_file_fails_clearly(api):
    assert api.client.post(f"{V2}/imports/calendar", json={"workspace": "work", "path": "nope.ics"}
                           ).status_code == 404
    assert api.client.post(f"{V2}/imports/calendar", json={"workspace": "work", "path": "a.txt"}
                           ).status_code == 422


# ---------------- caching without stale answers ----------------

def test_calendar_reads_are_cached_until_the_events_change(api, isolated_run):
    api.client.post(f"{V2}/events", json={"title": "Stand-up", "start_at": "2026-03-09T09:00:00+05:30",
                                          "end_at": "2026-03-09T09:15:00+05:30", "recurrence": "FREQ=DAILY"})
    window = {"start": "2026-03-01T00:00:00Z", "end": "2026-04-01T00:00:00Z"}
    first = api.client.get(f"{V2}/events/occurrences", params=window).json()
    second = api.client.get(f"{V2}/events/occurrences", params=window).json()
    assert first == second and len(recorded(isolated_run, "cache.hit")) == 1
    hit = recorded(isolated_run, "cache.hit")[0]
    assert hit["details"]["saved_ms"] >= 0

    event_id = first[0]["event_id"]
    current = api.client.get(f"{V2}/events/{event_id}")
    api.client.patch(f"{V2}/events/{event_id}", json={"title": "Daily stand-up"},
                     headers={"If-Match": current.headers["ETag"]})
    third = api.client.get(f"{V2}/events/occurrences", params=window).json()
    assert {o["title"] for o in third} == {"Daily stand-up"}            # never the old title
    assert recorded(isolated_run, "cache.miss")[-1]["details"]["reason"] == "changed"


def test_a_change_made_by_another_process_is_seen_too(api, tmp_path):
    window = {"start": "2026-03-01T00:00:00Z", "end": "2026-04-01T00:00:00Z"}
    assert api.client.get(f"{V2}/events/occurrences", params=window).json() == []
    other = open_store(tmp_path / "data" / "assistant.db", tmp_path / "data" / "backups")   # e.g. the CLI
    other.events.create({"title": "Added elsewhere", "start_at": datetime.fromisoformat("2026-03-12T10:00:00+00:00"),
                         "end_at": datetime.fromisoformat("2026-03-12T11:00:00+00:00"), "timezone": "UTC"})
    other.close()
    titles = [o["title"] for o in api.client.get(f"{V2}/events/occurrences", params=window).json()]
    assert titles == ["Added elsewhere"]


def test_the_briefing_is_never_out_of_date(make_api):
    clock = FakeClock(ist(2026, 3, 9, 8, 0))
    api = make_api(clock=clock)
    before = api.client.get(f"{V2}/briefing").json()
    assert "Tasks: nothing overdue or due today." in before["lines"]
    api.client.post(f"{V2}/tasks", json={"title": "Send the deck", "due_at": "2026-03-09T17:00:00+05:30"})
    after = api.client.get(f"{V2}/briefing").json()                    # same minute, changed data
    assert "  Today: Send the deck (by 17:00)" in after["lines"]


# ---------------- one screen for everything ----------------

def test_activity_shows_what_everything_is_doing(make_api):
    from assistant.jobs import JobKind, PermanentJobError

    clock = FakeClock(ist(2026, 3, 9, 9, 0))
    api = make_api(clock=clock)
    jobs = api.services.jobs

    def broken(ctx):
        raise PermanentJobError("the shared drive is not mounted")

    jobs.registry.add(JobKind("t.sync", broken, "sync a folder"))
    jobs.enqueue("t.sync", {})
    jobs.run_due()
    jobs.enqueue("maintenance.daily", {}, run_at=clock.now() + timedelta(hours=1))
    jobs.enqueue("import.calendar", {"workspace": "work", "path": "x.ics"})
    api.client.post(f"{V2}/reminders", json={"title": "Stretch", "when": "in 2 hours"})
    view = api.client.get(f"{V2}/activity").json()
    assert view["jobs"]["counts"]["dead"] == 1 and view["jobs"]["counts"]["waiting"] == 1
    assert view["jobs"]["counts"]["due"] == 1
    assert view["jobs"]["failing"][0]["last_error"].endswith("the shared drive is not mounted")
    assert [j["kind"] for j in view["jobs"]["next"]] == ["import.calendar", "maintenance.daily"]
    assert view["schedules"][0]["title"] == "Stretch"
    assert view["notifications"]["unread"] == 1                       # the dead job is shown
    assert view["workers"]["limit"] == 2 and isinstance(view["seq"], int)

    page = api.client.get(f"{V2}/jobs", params={"status": "dead"}).json()
    assert page["count"] == 1 and page["items"][0]["note"].startswith("stopped:")
    one = api.client.get(f"{V2}/jobs/{page['items'][0]['id']}").json()
    assert one["attempt_log"][0]["error"].endswith("not mounted")
    note_id = view["notifications"]["latest"][0]["id"]
    assert api.client.post(f"{V2}/notifications/{note_id}/read").json()["read_at"] is not None
    assert api.client.get(f"{V2}/activity").json()["notifications"]["unread"] == 0


def test_new_routes_exist_only_in_v2(api):
    assert api.client.get("/api/v1/jobs").status_code == 404
    assert api.client.get(f"{V2}/jobs").status_code == 200
