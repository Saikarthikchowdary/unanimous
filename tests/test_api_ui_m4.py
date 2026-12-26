"""UI M4 backend addition: editing a reminder (PATCH /reminders/{id})."""

import pytest

from assistant.clock import FakeClock
from tests.m4_helpers import V2, ist


@pytest.fixture
def clocked(make_api):
    clock = FakeClock(ist(2026, 3, 6, 17, 0))
    api = make_api(clock=clock)
    api.clock = clock
    return api


def reminder(api, **body):
    response = api.client.post(f"{V2}/reminders", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_edit_title_note_time_and_repeat(clocked):
    made = reminder(clocked, title="Send Vikram the extract", at="2026-03-06T17:30:00+05:30", note="the Q1 one")
    assert made["note"] == "the Q1 one"
    changed = clocked.client.patch(f"{V2}/reminders/{made['id']}", json={
        "title": "Send Vikram the Q1 extract", "when": "monday 9am", "repeat": "FREQ=WEEKLY;BYDAY=MO",
        "note": ""})
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["title"] == "Send Vikram the Q1 extract" and body["note"] == ""
    assert body["next_run_local"] == "2026-03-09T09:00:00+05:30" and body["rule"] == "FREQ=WEEKLY;BYDAY=MO"
    stop = clocked.client.patch(f"{V2}/reminders/{made['id']}", json={"repeat": None})
    assert stop.json()["rule"] is None


def test_pause_and_resume_and_what_is_refused(clocked):
    made = reminder(clocked, title="Stand-up", at="2026-03-06T17:30:00+05:30")
    paused = clocked.client.patch(f"{V2}/reminders/{made['id']}", json={"enabled": False})
    assert paused.json()["enabled"] is False
    clocked.clock.set(ist(2026, 3, 6, 18, 0))
    clocked.services.jobs.run_due()
    assert clocked.client.get(f"{V2}/notifications", params={"kind": "reminder"}).json()["items"] == []
    late = clocked.client.patch(f"{V2}/reminders/{made['id']}", json={"enabled": True})
    assert late.status_code == 422 and "already passed" in late.json()["error"]["message"]
    past = clocked.client.patch(f"{V2}/reminders/{made['id']}", json={"at": "2026-03-01T09:00:00+05:30"})
    assert past.status_code == 422
    empty = clocked.client.patch(f"{V2}/reminders/{made['id']}", json={})
    assert empty.status_code == 422
    assert clocked.client.patch(f"{V2}/reminders/daily-briefing", json={"title": "x"}).status_code in (404, 422)
    assert clocked.client.patch(f"{V2}/reminders/nope", json={"title": "x"}).status_code == 404
