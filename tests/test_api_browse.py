"""UI M2: the task and note lists are searched, filtered, sorted and paged by the backend (gap U-B5)."""

V2 = "/api/v2"


def add(api, kind, **values):
    response = api.client.post(f"{V2}/{kind}", json=values)
    assert response.status_code == 201, response.text
    return response.json()


def titles(response):
    assert response.status_code == 200, response.text
    return [item["title"] for item in response.json()["items"]]


def test_search_needs_every_word_in_any_case(api):
    add(api, "tasks", title="Send the charter", notes="to Meera")
    add(api, "tasks", title="Book train", notes="charter flight? no")
    add(api, "tasks", title="Call 50% club")
    assert titles(api.client.get(f"{V2}/tasks", params={"q": "CHARTER"})) == ["Book train", "Send the charter"]
    assert titles(api.client.get(f"{V2}/tasks", params={"q": "charter meera"})) == ["Send the charter"]
    assert titles(api.client.get(f"{V2}/tasks", params={"q": "50%"})) == ["Call 50% club"]
    assert titles(api.client.get(f"{V2}/tasks", params={"q": "0%"})) == ["Call 50% club"]
    assert titles(api.client.get(f"{V2}/tasks", params={"q": "%"})) == ["Call 50% club"]   # % is a letter, not a wildcard


def test_sorts_and_their_natural_order(api):
    add(api, "tasks", title="b", priority="low", due_at="2026-03-02T09:00:00Z")
    add(api, "tasks", title="A", priority="urgent")
    add(api, "tasks", title="c", priority="high", due_at="2026-03-01T09:00:00Z")
    assert titles(api.client.get(f"{V2}/tasks", params={"sort": "title"})) == ["A", "b", "c"]
    assert titles(api.client.get(f"{V2}/tasks", params={"sort": "title", "order": "desc"})) == ["c", "b", "A"]
    assert titles(api.client.get(f"{V2}/tasks", params={"sort": "priority"})) == ["A", "c", "b"]
    assert titles(api.client.get(f"{V2}/tasks", params={"sort": "due"})) == ["c", "b", "A"]           # no date: last
    assert titles(api.client.get(f"{V2}/tasks", params={"sort": "due", "order": "desc"})) == ["b", "c", "A"]
    assert api.client.get(f"{V2}/tasks", params={"sort": "body"}).status_code == 422
    assert api.client.get(f"{V2}/notes", params={"sort": "due"}).status_code == 422


def test_filters(api):
    add(api, "tasks", title="soon", priority="high", due_at="2026-03-01T09:00:00Z")
    add(api, "tasks", title="later", due_at="2026-04-01T09:00:00Z")
    add(api, "notes", title="pinned", tags=["work", "q1"], pinned=True)
    add(api, "notes", title="plain", tags=["home"])
    assert titles(api.client.get(f"{V2}/tasks", params={"priority": "high"})) == ["soon"]
    assert titles(api.client.get(f"{V2}/tasks", params={"due_before": "2026-03-15T00:00:00Z"})) == ["soon"]
    assert titles(api.client.get(f"{V2}/tasks", params={"due_after": "2026-03-15T00:00:00Z"})) == ["later"]
    assert titles(api.client.get(f"{V2}/notes", params={"tag": "q1"})) == ["pinned"]
    assert titles(api.client.get(f"{V2}/notes", params={"pinned": "false"})) == ["plain"]
    wrong = api.client.get(f"{V2}/notes", params={"priority": "high"})
    assert wrong.status_code == 422 and wrong.json()["error"]["details"]["problems"][0]["field"] == "priority"


def test_pages_carry_the_total_and_never_repeat(api):
    for n in range(7):
        add(api, "notes", title=f"note {n}")
    seen, offset = [], 0
    while offset is not None:
        page = api.client.get(f"{V2}/notes", params={"limit": 3, "offset": offset, "sort": "title"}).json()
        assert page["total"] == 7
        seen += [item["title"] for item in page["items"]]
        offset = page["next_offset"]
    assert seen == [f"note {n}" for n in range(7)]


def test_trash_can_be_searched_too(api):
    task = add(api, "tasks", title="Old idea")
    add(api, "tasks", title="Keep")
    api.client.delete(f"{V2}/tasks/{task['id']}", headers={"If-Match": '"1"'})
    assert titles(api.client.get(f"{V2}/tasks", params={"trash": "true", "q": "idea"})) == ["Old idea"]
    assert titles(api.client.get(f"{V2}/tasks", params={"q": "idea"})) == []


def test_projects_are_listed_by_name(api):
    store = api.services.store
    store.projects.create({"name": "beacon"})
    alpha = store.projects.create({"name": "Alpha"})
    add(api, "tasks", title="in alpha", project_id=alpha["id"])
    add(api, "tasks", title="loose")
    assert [p["name"] for p in api.client.get(f"{V2}/projects").json()] == ["Alpha", "beacon"]
    assert titles(api.client.get(f"{V2}/tasks", params={"project_id": alpha["id"]})) == ["in alpha"]


def test_several_statuses_at_once(api):
    add(api, "tasks", title="todo")
    add(api, "tasks", title="doing", status="in_progress")
    add(api, "tasks", title="done", status="done")
    open_tasks = api.client.get(f"{V2}/tasks", params={"status": "todo,in_progress", "sort": "title"})
    assert titles(open_tasks) == ["doing", "todo"] and open_tasks.json()["total"] == 2
