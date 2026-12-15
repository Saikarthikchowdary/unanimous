"""Tasks and notes through the API: shapes, stale copies, safe retries, history, trash."""

V2 = "/api/v2"


def new_task(api, **values):
    response = api.client.post(f"{V2}/tasks", json={"title": "Send charter", **values})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_read_and_etag(api):
    task = new_task(api, priority="high", due_at="2026-03-12T17:00:00+05:30")
    response = api.client.get(f"{V2}/tasks/{task['id']}")
    assert response.headers["etag"] == '"1"'
    assert response.json()["due_at"] == "2026-03-12T11:30:00Z"                 # stored and returned in UTC
    created = api.client.post(f"{V2}/tasks", json={"title": "x"})
    assert created.headers["location"].endswith(created.json()["id"])


def test_change_needs_the_version_you_read(api):
    task = new_task(api)
    missing = api.client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "x"})
    assert missing.status_code == 428 and missing.json()["error"]["code"] == "precondition_required"
    ok = api.client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "x"}, headers={"If-Match": '"1"'})
    assert ok.status_code == 200 and ok.headers["etag"] == '"2"'


def test_stale_tab_merges_different_fields_and_refuses_the_same_field(api):
    """A browser tab open for a week still has version 1."""
    task = new_task(api)
    api.client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "phone sync"}, headers={"If-Match": '"1"'})
    merged = api.client.patch(f"{V2}/tasks/{task['id']}", json={"priority": "urgent"}, headers={"If-Match": '"1"'})
    assert merged.status_code == 200
    assert merged.json()["notes"] == "phone sync" and merged.json()["priority"] == "urgent"
    clash = api.client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "tab"}, headers={"If-Match": '"1"'})
    assert clash.status_code == 409
    assert clash.json()["error"]["details"] == {"fields": ["notes"], "current_version": 3}


def test_stale_delete_is_refused(api):
    task = new_task(api)
    api.client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "x"}, headers={"If-Match": '"1"'})
    assert api.client.delete(f"{V2}/tasks/{task['id']}", headers={"If-Match": '"1"'}).status_code == 412
    assert api.client.delete(f"{V2}/tasks/{task['id']}", headers={"If-Match": '"2"'}).status_code == 200
    assert api.client.get(f"{V2}/tasks/{task['id']}").status_code == 404
    assert api.client.post(f"{V2}/tasks/{task['id']}/undelete").status_code == 200


def test_retry_with_the_same_key_is_not_done_twice(api):
    """Aisha restarts her import script half-way: repeated requests carry the same keys."""
    headers = {"Idempotency-Key": "import-row-17"}
    first = api.client.post(f"{V2}/tasks", json={"title": "Row 17"}, headers=headers)
    again = api.client.post(f"{V2}/tasks", json={"title": "Row 17"}, headers=headers)
    assert first.status_code == again.status_code == 201
    assert again.headers["idempotent-replayed"] == "true" and again.json()["id"] == first.json()["id"]
    assert len(api.client.get(f"{V2}/tasks").json()["items"]) == 1
    reused = api.client.post(f"{V2}/tasks", json={"title": "Another"}, headers=headers)
    assert reused.status_code == 422 and reused.json()["error"]["code"] == "idempotency_key_reused"


def test_failed_request_releases_its_key(api):
    """Only successes are remembered: after a refused attempt, the same key may try again."""
    headers = {"Idempotency-Key": "k-fail"}
    task = new_task(api)
    assert api.client.post(f"{V2}/tasks/{task['id']}/complete", headers=headers).status_code == 428
    retried = api.client.post(f"{V2}/tasks/{task['id']}/complete", headers={**headers, "If-Match": '"1"'})
    assert retried.status_code == 200 and retried.json()["status"] == "done"
    replay = api.client.post(f"{V2}/tasks/{task['id']}/complete", headers={**headers, "If-Match": '"1"'})
    assert replay.headers["idempotent-replayed"] == "true"


def test_complete_and_reopen(api):
    task = new_task(api)
    done = api.client.post(f"{V2}/tasks/{task['id']}/complete", headers={"If-Match": '"1"'}).json()
    assert done["status"] == "done" and done["completed_at"]
    again = api.client.post(f"{V2}/tasks/{task['id']}/complete", headers={"If-Match": "*"}).json()
    assert again["version"] == done["version"]                                  # already done: no change
    reopened = api.client.post(f"{V2}/tasks/{task['id']}/reopen", headers={"If-Match": "*"}).json()
    assert reopened["status"] == "todo" and reopened["completed_at"] is None


def test_validation_errors_name_the_field_but_never_echo_values(api):
    response = api.client.post(f"{V2}/tasks", json={"title": "x", "due_at": "sk-ant-SECRET-pasted-here",
                                                    "colour": "red"})
    assert response.status_code == 422
    body = response.json()
    fields = {p["field"] for p in body["error"]["details"]["problems"]}
    assert fields == {"body.due_at", "body.colour"}
    assert "SECRET" not in response.text
    naive = api.client.post(f"{V2}/tasks", json={"title": "x", "due_at": "2026-03-12T17:00:00"})
    assert naive.status_code == 422                                             # time without a zone
    null_title = api.client.patch(f"{V2}/tasks/{new_task(api)['id']}", json={"title": None},
                                  headers={"If-Match": "*"})
    assert null_title.status_code == 422


def test_notes_history_restore_and_search(api):
    note = api.client.post(f"{V2}/notes", json={"title": "Vendor shortlist", "body": "Kestrel and Veridian"}).json()
    api.client.patch(f"{V2}/notes/{note['id']}", json={"body": "Only Veridian now"}, headers={"If-Match": '"1"'})
    history = api.client.get(f"{V2}/notes/{note['id']}/history").json()
    assert [h["version"] for h in history] == [1, 2]
    restored = api.client.post(f"{V2}/notes/{note['id']}/history/1/restore", headers={"If-Match": '"2"'})
    assert restored.json()["body"] == "Kestrel and Veridian" and restored.json()["version"] == 3
    hits = api.client.get(f"{V2}/notes/search", params={"q": "kestrel"}).json()
    assert [h["id"] for h in hits] == [note["id"]]
    everywhere = api.client.get(f"{V2}/search", params={"q": "veridian"}).json()
    assert everywhere[0]["kind"] == "note"


def test_unknown_things_have_the_same_error_shape(api):
    for response in (api.client.get(f"{V2}/tasks/nope"), api.client.get("/api/v2/nothing-here"),
                     api.client.put(f"{V2}/tasks")):
        error = response.json()["error"]
        assert set(error) == {"code", "message", "details", "request_id"}
        assert error["request_id"] == response.headers["x-request-id"]


def test_paging_in_v2(api):
    for number in range(5):
        new_task(api, title=f"t{number}")
    page = api.client.get(f"{V2}/tasks", params={"limit": 2}).json()
    assert page["count"] == 2 and page["next_offset"] == 2
    last = api.client.get(f"{V2}/tasks", params={"limit": 2, "offset": 4}).json()
    assert last["count"] == 1 and last["next_offset"] is None
