"""M4: scheduled work - reminders, the daily briefing, nightly clean-up - with the M3 time rules,
the missed-work rule of each kind, travel, clock changes and restarts."""

import sys
import threading
from datetime import UTC, datetime

import pytest

from assistant.clock import FakeClock
from assistant.jobs.scheduler import occurrences_between
from assistant.services.container import build_services
from tests.m4_helpers import V2, ist, recorded

FRIDAY_EVENING = ist(2026, 3, 6, 17, 0)
MONDAY_MORNING = ist(2026, 3, 9, 9, 0)


@pytest.fixture
def clocked(make_api):
    clock = FakeClock(FRIDAY_EVENING)
    api = make_api(clock=clock)
    api.clock = clock
    return api


def reminder(api, **body):
    response = api.client.post(f"{V2}/reminders", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def notes(api, kind=None):
    response = api.client.get(f"{V2}/notifications", params={"kind": kind} if kind else {})
    return response.json()["items"]


# ---------------- one-off reminders ----------------

def test_a_reminder_fires_once_at_its_time(clocked):
    made = reminder(clocked, title="Send Vikram the extract", at="2026-03-06T17:30:00+05:30")
    assert made["next_run_local"] == "2026-03-06T17:30:00+05:30" and made["floating"] is False
    clocked.clock.set(ist(2026, 3, 6, 17, 29))
    clocked.services.jobs.run_due()
    assert notes(clocked, "reminder") == []
    clocked.clock.set(ist(2026, 3, 6, 17, 30))
    clocked.services.jobs.run_due()
    clocked.clock.set(ist(2026, 3, 6, 19, 0))
    clocked.services.jobs.run_due()
    [shown] = notes(clocked, "reminder")
    assert shown["title"] == "Send Vikram the extract" and shown["late_seconds"] == 0
    assert clocked.client.get(f"{V2}/schedules/{made['id']}").json()["next_run_at"] is None


def test_reminders_in_words_and_what_is_refused(clocked):
    monday = reminder(clocked, title="Call the bank", when="Monday at 7am")
    assert monday["next_run_local"] == "2026-03-09T07:00:00+05:30"
    day_only = reminder(clocked, title="Renew passport", when="Monday")
    assert day_only["next_run_local"] == "2026-03-09T09:00:00+05:30"           # a day alone means 09:00
    refused = {
        "not understood": {"title": "x", "when": "sometime after the offsite"},
        "in the past": {"title": "x", "at": "2026-03-06T09:00:00+05:30"},
        "both": {"title": "x", "at": "2026-03-07T09:00:00+05:30", "when": "Monday"},
        "bad zone": {"title": "x", "when": "Monday", "timezone": "Mars/Olympus"},
        "bad rule": {"title": "x", "when": "Monday", "repeat": "FREQ=SOMETIMES"},
        "no time zone": {"title": "x", "at": "2026-03-09T09:00:00"},
    }
    for case, body in refused.items():
        response = clocked.client.post(f"{V2}/reminders", json=body)
        assert response.status_code == 422, (case, response.text)


# ---------------- the weekend away ----------------

def set_up_lenas_week(api):
    early = reminder(api, title="Prepare Monday stand-up", at="2026-03-09T07:00:00+05:30")
    daily = reminder(api, title="Take vitamins", at="2026-03-07T08:00:00+05:30", repeat="FREQ=DAILY")
    api.client.put(f"{V2}/briefing/schedule", json={"time": "07:30"})
    api.services.schedules.ensure_maintenance()
    return early, daily


def test_monday_after_a_weekend_off_each_kind_follows_its_rule(clocked, isolated_run):
    early, daily = set_up_lenas_week(clocked)
    clocked.services.jobs.run_due()                       # Friday 17:00: nothing due yet
    clocked.clock.set(MONDAY_MORNING)                      # laptop closed until Monday 09:00
    clocked.services.jobs.run_due()

    reminders = {n["title"]: n for n in notes(clocked, "reminder")}
    assert set(reminders) == {"Prepare Monday stand-up", "Take vitamins"}
    one_off = reminders["Prepare Monday stand-up"]                      # run_late: once, marked late
    assert one_off["late_seconds"] == 2 * 3600 and "Late by 2 h" in one_off["body"]
    vitamins = reminders["Take vitamins"]                               # repeating: merged
    assert vitamins["data"]["merged"]["count"] == 3 and "Missed 3 times" in vitamins["body"]

    [briefing] = notes(clocked, "briefing")                            # merged: ONE briefing
    assert briefing["data"]["missed"]["count"] == 3
    assert "covers all of that time" in briefing["body"]
    assert "2 reminder(s) shown" in briefing["body"]                    # reminders ran first (priority)

    dropped, _ = clocked.services.store.jobs.list_items("dropped")      # drop: written down, with why
    assert len(dropped) == 1 and dropped[0]["kind"] == "maintenance.daily"
    assert "3 run(s)" in dropped[0]["note"] and "rule 'drop'" in dropped[0]["note"]
    missed = recorded(isolated_run, "schedule.missed")
    assert {e["details"]["rule"] for e in missed} == {"run_late", "merge", "drop"}

    # Nothing fires twice: not on the next tick, and not after a restart.
    clocked.services.jobs.run_due()
    again = build_services(clocked.holder["settings"], clocked.services.store, background_hooks=False,
                           clock=clocked.clock)
    again.jobs.run_due()
    assert len(notes(clocked, "reminder")) == 2 and len(notes(clocked, "briefing")) == 1


def test_two_schedulers_at_once_fire_an_occurrence_once(clocked):
    reminder(clocked, title="Only once", at="2026-03-06T17:05:00+05:30")
    other = build_services(clocked.holder["settings"], clocked.services.store, background_hooks=False,
                           clock=clocked.clock)
    clocked.clock.set(ist(2026, 3, 6, 17, 6))
    added = []
    threads = [threading.Thread(target=lambda s=s: added.extend(s.jobs.scheduler.tick()))
               for s in (clocked.services, other) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(added) == 1
    clocked.services.jobs.run_due()
    assert len(notes(clocked, "reminder")) == 1


# ---------------- clock changes and travel ----------------

def test_a_repeating_reminder_keeps_its_wall_clock_time_across_clock_changes():
    schedule = {"start_local": "2026-03-07T02:30", "rule": "FREQ=DAILY", "timezone": "America/New_York"}
    spring = occurrences_between(schedule, "America/New_York", None, datetime(2026, 3, 10, tzinfo=UTC))
    assert [(name, moment.strftime("%m-%d %H:%M")) for name, moment in spring] == [
        ("2026-03-07T02:30", "03-07 07:30"),           # EST
        ("2026-03-08T02:30", "03-08 07:30"),           # 02:30 does not exist: moved forward to 03:30 EDT
        ("2026-03-09T02:30", "03-09 06:30"),           # EDT
    ]
    autumn = {"start_local": "2026-10-31T01:30", "rule": "FREQ=DAILY", "timezone": "America/New_York"}
    fall = occurrences_between(autumn, "America/New_York", None, datetime(2026, 11, 3, tzinfo=UTC))
    assert [(name, moment.strftime("%m-%d %H:%M")) for name, moment in fall] == [
        ("2026-10-31T01:30", "10-31 05:30"),
        ("2026-11-01T01:30", "11-01 05:30"),           # happens twice that night: fires once, the first
        ("2026-11-02T01:30", "11-02 06:30"),
    ]


def test_the_floating_briefing_follows_her_abroad_without_repeating_a_day(clocked):
    clocked.clock.set(ist(2026, 3, 5, 20, 0))
    clocked.client.put(f"{V2}/briefing/schedule", json={"time": "07:30"})
    fixed = reminder(clocked, title="Call Bengaluru office", at="2026-03-09T09:00:00+05:30")
    clocked.clock.set(ist(2026, 3, 6, 7, 31))
    clocked.services.jobs.run_due()                                   # Friday's briefing in India
    assert len(notes(clocked, "briefing")) == 1

    clocked.clock.set(datetime(2026, 3, 6, 20, 0, tzinfo=UTC))         # landed in London
    clocked.holder["settings"] = clocked.holder["settings"].model_copy(update={"timezone": "Europe/London"})
    clocked.services.jobs.run_due()
    briefing = clocked.client.get(f"{V2}/briefing/schedule").json()
    assert briefing["zone_now"] == "Europe/London"
    assert briefing["next_run_at"] == "2026-03-07T07:30:00Z"           # 07:30 where she is now
    assert len(notes(clocked, "briefing")) == 1                       # Friday 07:30 London: already had it
    still = clocked.client.get(f"{V2}/schedules/{fixed['id']}").json()
    assert still["next_run_local"] == "2026-03-09T09:00:00+05:30"      # a fixed reminder keeps its zone

    clocked.clock.set(datetime(2026, 3, 7, 7, 31, tzinfo=UTC))
    clocked.services.jobs.run_due()
    assert len(notes(clocked, "briefing")) == 2


def test_the_briefing_moves_with_the_clocks_in_london():
    schedule = {"start_local": "2026-03-27T07:30", "rule": "FREQ=DAILY", "timezone": None}
    found = occurrences_between(schedule, "Europe/London", None, datetime(2026, 3, 31, tzinfo=UTC))
    assert [m.strftime("%m-%d %H:%M") for _, m in found] == [
        "03-27 07:30", "03-28 07:30", "03-29 06:30", "03-30 06:30"]    # 07:30 local before and after


# ---------------- hooks hear about reminders ----------------

def test_the_reminder_due_hook_runs_the_users_script(make_api, tmp_path):
    out = tmp_path / "hook-out.txt"
    script = tmp_path / "hook.py"
    script.write_text("import os, sys\nopen(sys.argv[1], 'a').write(os.environ['ASSISTANT_EVENT'] + ' ' +"
                      " os.environ['ASSISTANT_DELIVERY_ID'] + ' ' + sys.stdin.read() + '\\n')\n",
                      encoding="utf-8")
    clock = FakeClock(FRIDAY_EVENING)
    api = make_api(clock=clock, hooks=[{"name": "popup", "events": ["reminder.due"],
                                        "command": [sys.executable, str(script), str(out)]}])
    reminder(api, title="Stretch", at="2026-03-06T17:10:00+05:30")
    clock.set(ist(2026, 3, 6, 17, 10))
    api.services.jobs.run_due()
    line = out.read_text(encoding="utf-8")
    assert line.startswith("reminder.due ") and '"Stretch"' in line


def test_a_failing_hook_script_is_retried_through_the_queue(make_api, tmp_path):
    marker = tmp_path / "failed-once"
    script = tmp_path / "flaky.py"
    script.write_text("import sys, pathlib\np = pathlib.Path(sys.argv[1])\n"
                      "if not p.exists():\n    p.write_text('x')\n    sys.exit('disk busy')\n", encoding="utf-8")
    clock = FakeClock(FRIDAY_EVENING)
    api = make_api(clock=clock, background_hooks=True,
                   hooks=[{"name": "flaky", "events": ["task.created"],
                           "command": [sys.executable, str(script), str(marker)]}])
    api.client.post(f"{V2}/tasks", json={"title": "anything"})
    api.services.jobs.run_due()
    [delivery] = api.client.get(f"{V2}/hooks/deliveries").json()
    assert delivery["status"] == "retrying" and "disk busy" in delivery["error"]
    [job] = api.client.get(f"{V2}/jobs", params={"kind": "hook.deliver"}).json()["items"]
    clock.set(datetime.fromisoformat(job["run_at"].replace("Z", "+00:00")))
    api.services.jobs.run_due()
    [delivery] = api.client.get(f"{V2}/hooks/deliveries").json()
    assert delivery["status"] == "delivered"
    assert api.services.jobs.get(job["id"])["attempts"] == 2


def test_schedules_can_be_listed_and_deleted(clocked):
    made = reminder(clocked, title="Water plants", when="Monday 8am", repeat="FREQ=WEEKLY", floating=True)
    clocked.client.put(f"{V2}/briefing/schedule", json={"time": "7:45", "timezone": "Asia/Kolkata"})
    listed = {s["type"]: s for s in clocked.client.get(f"{V2}/schedules").json()}
    assert listed["reminder"]["floating"] is True and listed["briefing"]["floating"] is False
    assert listed["briefing"]["start_local"].endswith("07:45")
    assert clocked.client.delete(f"{V2}/schedules/{made['id']}").status_code == 204
    assert clocked.client.get(f"{V2}/reminders").json() == []
    assert clocked.client.delete(f"{V2}/briefing/schedule").status_code == 204
    assert clocked.client.get(f"{V2}/briefing/schedule").status_code == 404
