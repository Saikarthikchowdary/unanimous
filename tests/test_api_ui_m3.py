"""UI M3 backend additions: 'this and following' (series split), allowed folders, locating a path."""

import pytest
from fastapi.testclient import TestClient

from assistant.api import create_app
from assistant.settings import SettingsStore
from tests.conftest import API_TOKEN

V2 = "/api/v2"


def weekly(api, **extra):
    body = {"title": "Helio Foods weekly", "start_at": "2026-03-04T15:00:00+05:30",
            "end_at": "2026-03-04T16:00:00+05:30", "timezone": "Asia/Kolkata",
            "recurrence": "FREQ=WEEKLY;BYDAY=WE", **extra}
    response = api.client.post(f"{V2}/events", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def occurrences(api, event_id=None):
    params = {"start": "2026-03-01T00:00:00Z", "end": "2026-04-15T00:00:00Z"}
    if event_id:
        params["event_id"] = event_id
    return api.client.get(f"{V2}/events/occurrences", params=params).json()


def test_this_and_following_splits_the_series_in_one_step(api):
    event = weekly(api)
    api.client.delete(f"{V2}/events/{event['id']}/occurrences/2026-03-25T15:00", headers={"If-Match": '"1"'})
    split = api.client.post(f"{V2}/events/{event['id']}/split", headers={"If-Match": '"2"', "Idempotency-Key": "k1"},
                            json={"occurrence": "2026-03-11T15:00",
                                  "changes": {"start_at": "2026-03-11T16:00:00+05:30",
                                              "end_at": "2026-03-11T17:00:00+05:30"}})
    assert split.status_code == 200, split.text
    body = split.json()
    assert body["previous"]["recurrence"].endswith("UNTIL=20260304T093000Z")      # last one: 4 March 15:00 IST
    assert body["series"]["exceptions"] == {"2026-03-25T16:00": {"cancelled": True}}  # the skip moved along
    starts = [o["start_local"][:16] for o in occurrences(api)]
    assert starts[:3] == ["2026-03-04T15:00", "2026-03-11T16:00", "2026-03-18T16:00"]
    assert "2026-03-25T16:00" not in starts
    again = api.client.post(f"{V2}/events/{event['id']}/split", headers={"If-Match": '"2"', "Idempotency-Key": "k1"},
                            json={"occurrence": "2026-03-11T15:00",
                                  "changes": {"start_at": "2026-03-11T16:00:00+05:30",
                                              "end_at": "2026-03-11T17:00:00+05:30"}})
    assert again.json()["series"]["id"] == body["series"]["id"]
    assert len(api.client.get(f"{V2}/events").json()["items"]) == 2               # split once, not twice


def test_a_retry_without_the_key_finds_the_split_instead_of_doing_it_twice(api):
    event = weekly(api)
    request = {"occurrence": "2026-03-18T15:00", "changes": {"title": "Helio Foods (new owner)"}}
    first = api.client.post(f"{V2}/events/{event['id']}/split", headers={"If-Match": '"1"'}, json=request).json()
    second = api.client.post(f"{V2}/events/{event['id']}/split", headers={"If-Match": '"1"'}, json=request)
    assert second.status_code == 200 and second.json()["series"]["id"] == first["series"]["id"]


def test_split_keeps_a_count_and_refuses_the_first_event_and_stale_versions(api):
    event = weekly(api, recurrence="FREQ=WEEKLY;BYDAY=WE;COUNT=5")
    first = api.client.post(f"{V2}/events/{event['id']}/split", headers={"If-Match": '"1"'},
                            json={"occurrence": "2026-03-04T15:00", "changes": {"title": "x"}})
    assert first.status_code == 422 and "first event" in first.json()["error"]["message"]
    stale = api.client.post(f"{V2}/events/{event['id']}/split", headers={"If-Match": '"7"'},
                            json={"occurrence": "2026-03-18T15:00", "changes": {"title": "x"}})
    assert stale.status_code == 409
    ok = api.client.post(f"{V2}/events/{event['id']}/split", headers={"If-Match": '"1"'},
                         json={"occurrence": "2026-03-18T15:00", "changes": {"title": "Later"}}).json()
    assert ok["series"]["recurrence"].endswith("COUNT=3")
    assert len(occurrences(api)) == 5                                               # still five in all


@pytest.fixture
def folders(make_api, tmp_path):
    config = tmp_path / "config.toml"
    config.write_text("# mine\nlog_level = \"INFO\"\n", encoding="utf-8")
    env = tmp_path / "test.env"
    env.write_text("", encoding="utf-8")
    store = SettingsStore(config, env, {"data_dir": str(tmp_path / "data")})
    api = make_api()
    app = create_app(api.services, store.get, API_TOKEN, settings_store=store)
    client = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {API_TOKEN}"})
    (tmp_path / "Alpha" / "Reports").mkdir(parents=True)
    (tmp_path / "Alpha" / "Reports" / "plan.md").write_text("hi", encoding="utf-8")
    (tmp_path / "Pictures").mkdir()
    return client, config, tmp_path


def test_add_browse_and_remove_an_allowed_folder(folders):
    client, config, root = folders
    added = client.post(f"{V2}/files/workspaces", json={"path": str(root / "Alpha")})
    assert added.status_code == 200, added.text
    assert [w["name"] for w in added.json()] == ["Alpha"]
    assert "# mine" in config.read_text(encoding="utf-8") and "[workspaces]" in config.read_text(encoding="utf-8")
    assert [e["name"] for e in client.get(f"{V2}/files/Alpha", params={"path": "Reports"}).json()] == ["plan.md"]
    inside = client.post(f"{V2}/files/locate", json={"path": str(root / "Alpha" / "Reports")}).json()
    assert inside == {"inside": True, "workspace": "Alpha", "path": "Reports"}
    assert client.post(f"{V2}/files/locate", json={"path": str(root / "Pictures")}).json() == {"inside": False}
    assert client.post(f"{V2}/files/locate", json={"path": str(root / "Alpha-old")}).json() == {"inside": False}
    removed = client.delete(f"{V2}/files/workspaces/Alpha")
    assert removed.status_code == 200 and removed.json() == []
    assert client.get(f"{V2}/files/Alpha").status_code == 404
    assert (root / "Alpha" / "Reports" / "plan.md").exists()                         # nothing deleted on disk


@pytest.mark.parametrize("make_path, problem", [
    (lambda root: "relative/folder", "full path"),
    (lambda root: str(root / "missing"), "does not exist"),
    (lambda root: str(root.anchor), "whole drive"),
    (lambda root: str(root / "data"), "data folder"),
])
def test_unsafe_folders_are_refused(folders, make_path, problem):
    client, _, root = folders
    (root / "data").mkdir(exist_ok=True)
    response = client.post(f"{V2}/files/workspaces", json={"path": make_path(root)})
    assert response.status_code == 422 and problem in response.json()["error"]["message"]


def test_the_same_folder_twice_and_a_stale_screen_are_refused(folders):
    client, _, root = folders
    first = client.post(f"{V2}/files/workspaces", json={"path": str(root / "Alpha")})
    assert first.status_code == 200
    twice = client.post(f"{V2}/files/workspaces", json={"path": str(root / "Alpha"), "name": "again"})
    assert twice.status_code == 422 and "already allowed" in twice.json()["error"]["message"]
    stale = client.post(f"{V2}/files/workspaces", json={"path": str(root / "Pictures")}, headers={"If-Match": '"old"'})
    assert stale.status_code == 409
