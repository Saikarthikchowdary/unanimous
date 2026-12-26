"""Calendar through the API: repeating events, one-week changes, clashes, .ics import."""

from tests.test_ics_and_phrases import ICS

V2 = "/api/v2"
MARCH = {"start": "2026-03-01T00:00:00Z", "end": "2026-04-01T00:00:00Z"}


def weekly(api, **extra):
    body = {"title": "Weekly sync", "start_at": "2026-03-02T10:00:00-05:00", "end_at": "2026-03-02T11:00:00-05:00",
            "timezone": "America/New_York", "recurrence": "FREQ=WEEKLY;BYDAY=MO;COUNT=5", **extra}
    response = api.client.post(f"{V2}/events", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_time_zone_defaults_to_the_users_setting(api):
    body = {"title": "Standup", "start_at": "2026-03-02T09:30:00+05:30", "end_at": "2026-03-02T09:45:00+05:30"}
    assert api.client.post(f"{V2}/events", json=body).json()["timezone"] == "Asia/Kolkata"


def test_weekly_meeting_moves_once_then_the_clocks_change(api):
    """Aisha's weekly meeting: moved for one week only, then the clocks change."""
    event = weekly(api)
    moved = api.client.put(f"{V2}/events/{event['id']}/occurrences/2026-03-16T10:00",
                           json={"start_at": "2026-03-17T10:00:00-04:00", "end_at": "2026-03-17T11:00:00-04:00"},
                           headers={"If-Match": '"1"'})
    assert moved.status_code == 200, moved.text
    found = api.client.get(f"{V2}/events/occurrences", params=MARCH).json()
    local = [(o["occurrence"], o["start_local"][:16], o["moved"]) for o in found]
    assert local == [
        ("2026-03-02T10:00", "2026-03-02T10:00", False),
        ("2026-03-09T10:00", "2026-03-09T10:00", False),            # after the US clock change: still 10:00
        ("2026-03-16T10:00", "2026-03-17T10:00", True),             # this week only
        ("2026-03-23T10:00", "2026-03-23T10:00", False),
        ("2026-03-30T10:00", "2026-03-30T10:00", False),
    ]
    cancelled = api.client.delete(f"{V2}/events/{event['id']}/occurrences/2026-03-23T10:00", headers={"If-Match": '"2"'})
    assert cancelled.status_code == 200
    assert len(api.client.get(f"{V2}/events/occurrences", params=MARCH).json()) == 4
    back = api.client.post(f"{V2}/events/{event['id']}/occurrences/2026-03-23T10:00/restore", headers={"If-Match": '"3"'})
    assert back.status_code == 200 and "2026-03-23T10:00" not in back.json()["exceptions"]


def test_changing_an_occurrence_that_does_not_exist_is_refused(api):
    event = weekly(api)
    response = api.client.delete(f"{V2}/events/{event['id']}/occurrences/2026-03-17T10:00", headers={"If-Match": "*"})
    assert response.status_code == 422 and "does not happen" in response.json()["error"]["message"]


def test_changing_the_series_time_keeps_one_off_changes_at_the_new_time(api):
    """UI M3 ("all events", exceptions are kept): the skipped 9 March moves with the series to 14:00."""
    event = weekly(api)
    api.client.delete(f"{V2}/events/{event['id']}/occurrences/2026-03-09T10:00", headers={"If-Match": '"1"'})
    changed = api.client.patch(f"{V2}/events/{event['id']}", headers={"If-Match": '"2"'},
                               json={"start_at": "2026-03-02T14:00:00-05:00", "end_at": "2026-03-02T15:00:00-05:00"})
    assert changed.status_code == 200 and changed.json()["exceptions"] == {"2026-03-09T14:00": {"cancelled": True}}


def test_changing_the_series_time_zone_clears_one_off_changes(api):
    event = weekly(api)
    api.client.delete(f"{V2}/events/{event['id']}/occurrences/2026-03-09T10:00", headers={"If-Match": '"1"'})
    changed = api.client.patch(f"{V2}/events/{event['id']}", headers={"If-Match": '"2"'},
                               json={"timezone": "Europe/London"})
    assert changed.status_code == 200 and changed.json()["exceptions"] == {}


def test_clash_hint_when_two_things_overlap(api):
    weekly(api)                         # 9 March: 10:00-11:00 New York = 14:00-15:00 UTC
    # 20:30 India = 15:00 UTC: starts exactly when the sync ends - no clash, though the clocks differ.
    no_clash = api.client.post(f"{V2}/events", json={
        "title": "Call", "start_at": "2026-03-09T20:30:00+05:30", "end_at": "2026-03-09T21:00:00+05:30"}).json()
    assert no_clash["clashes"] == []
    # 19:45-20:15 India = 14:15-14:45 UTC: inside the sync.
    clash = api.client.post(f"{V2}/events", json={
        "title": "Overlap", "start_at": "2026-03-09T19:45:00+05:30", "end_at": "2026-03-09T20:15:00+05:30"}).json()
    assert len(clash["clashes"]) == 1 and clash["clashes"][0]["overlap_minutes"] == 30
    assert len(api.client.get(f"{V2}/events/clashes", params=MARCH).json()) == 1


def test_bad_repeat_rule_is_refused(api):
    response = api.client.post(f"{V2}/events", json={
        "title": "x", "start_at": "2026-03-02T10:00:00Z", "end_at": "2026-03-02T11:00:00Z", "recurrence": "sometimes"})
    assert response.status_code == 422
    response = api.client.post(f"{V2}/events", json={
        "title": "x", "start_at": "2026-03-02T10:00:00Z", "end_at": "2026-03-02T09:00:00Z"})
    assert response.status_code == 422


def test_ics_import_is_safe_to_repeat(api):
    first = api.client.post(f"{V2}/events/import-ics", json={"ics": ICS}).json()
    second = api.client.post(f"{V2}/events/import-ics", json={"ics": ICS}).json()
    assert first["created"] == 3 and len(first["problems"]) == 1
    assert second["created"] == 0 and second["already_there"] == 3
    standups = [o for o in api.client.get(f"{V2}/events/occurrences", params=MARCH).json()
                if o["title"].startswith("Partner standup")]
    assert len(standups) == 9                                       # 10 days, one cancelled


def test_time_phrase_endpoint(api):
    understood = api.client.get(f"{V2}/time/parse", params={
        "text": "tomorrow at 3pm", "reference": "2026-03-04T10:00:00+05:30"}).json()
    assert understood["understood"] and understood["at"] == "2026-03-05T15:00:00+05:30"
    assert api.client.get(f"{V2}/time/parse", params={"text": "whenever"}).json() == {
        "text": "whenever", "understood": False, "at": None, "all_day": None}
    assert api.client.get(f"{V2}/time/parse", params={"text": "noon", "timezone": "Mars/Base"}).status_code == 422
