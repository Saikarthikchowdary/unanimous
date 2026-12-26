"""Access, limits, versions, docs, hooks and request observability."""

import json
import sys
from datetime import date

from assistant import observability
from assistant.api import versions
from tests.conftest import API_TOKEN

V2 = "/api/v2"


# ---------------- access ----------------

def test_token_is_required(api):
    assert api.client.get(f"{V2}/tasks", headers={"Authorization": ""}).status_code == 401
    wrong = api.client.get(f"{V2}/tasks", headers={"Authorization": "Bearer guess"})
    assert wrong.status_code == 401 and wrong.headers["www-authenticate"] == "Bearer"
    assert API_TOKEN not in wrong.text
    assert api.client.get("/health", headers={"Authorization": ""}).json() == {"status": "ok"}


def test_requests_not_addressed_to_this_computer_are_refused(api):
    """Someone on the cafe wifi, or a web page using DNS tricks, sends a foreign Host header."""
    response = api.client.get(f"{V2}/tasks", headers={"Host": "assistant.attacker.example"})
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_host"
    assert api.client.get(f"{V2}/tasks", headers={"Host": "localhost:8765"}).status_code == 200


def test_no_cross_site_access(api):
    response = api.client.get(f"{V2}/tasks", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers


# ---------------- limits ----------------

def test_rate_limit_answers_429_with_retry_after(make_api):
    api = make_api(rate_limit_per_minute=3)
    codes = [api.client.get(f"{V2}/tasks").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    limited = api.client.get(f"{V2}/tasks")
    assert int(limited.headers["retry-after"]) >= 1 and limited.json()["error"]["code"] == "rate_limited"


def test_rate_limit_can_be_raised_live(make_api):
    api = make_api(rate_limit_per_minute=1)
    api.client.get(f"{V2}/tasks")
    assert api.client.get(f"{V2}/tasks").status_code == 429
    api.holder["settings"] = api.holder["settings"].model_copy(update={"rate_limit_per_minute": 1000})
    import time
    time.sleep(0.1)
    assert api.client.get(f"{V2}/tasks").status_code == 200


def test_body_size_limit(make_api):
    api = make_api(max_request_kb=1)
    big = {"title": "x", "notes": "y" * 2000}
    response = api.client.post(f"{V2}/tasks", json=big)
    assert response.status_code == 413 and response.json()["error"]["code"] == "payload_too_large"

    def chunks():                                     # no Content-Length: counted while reading
        yield b'{"title": "x", "notes": "'
        yield b"y" * 2000
        yield b'"}'
    streamed = api.client.post(f"{V2}/tasks", content=chunks(), headers={"Content-Type": "application/json"})
    assert streamed.status_code == 413
    assert api.client.get(f"{V2}/tasks").json()["count"] == 0


# ---------------- versions ----------------

def test_v1_still_works_but_announces_its_end(api):
    api.client.post(f"{V2}/tasks", json={"title": "x"})
    old = api.client.get("/api/v1/tasks")
    assert isinstance(old.json(), list) and len(old.json()) == 1                 # old shape: plain list
    assert old.headers["deprecation"] == "true" and "2027" in old.headers["sunset"]
    assert old.headers["link"] == '</api/v2/tasks>; rel="successor-version"'
    new = api.client.get(f"{V2}/tasks")
    assert "deprecation" not in new.headers and new.json()["count"] == 1
    assert api.client.get("/api").json()["current"] == "v2"


def test_v1_after_its_sunset_says_where_to_go(api, monkeypatch):
    monkeypatch.setitem(versions.SUPPORTED, 1, {"status": "deprecated", "sunset": date(2020, 1, 1)})
    gone = api.client.get("/api/v1/tasks")
    assert gone.status_code == 410 and "/api/v2" in gone.json()["error"]["message"]


# ---------------- docs ----------------

def test_docs_page_works_offline(api):
    page = api.client.get("/docs")
    assert page.status_code == 200
    assert "http://" not in page.text and "https://" not in page.text          # nothing from the internet
    assert "connect-src 'self'" in page.headers["content-security-policy"]
    spec = api.client.get("/openapi.json").json()
    assert "/api/v2/tasks" in spec["paths"] and "/api/v1/tasks" not in spec["paths"]


# ---------------- hooks ----------------

HOOK_SCRIPT = """
import json, os, sys
payload = json.load(sys.stdin)
with open(sys.argv[1], "a", encoding="utf-8") as out:
    out.write(json.dumps({"event": os.environ["ASSISTANT_EVENT"], "title": payload["record"]["title"],
                          "secret_seen": "ASSISTANT_API_TOKEN" in os.environ}) + "\\n")
"""


def test_a_local_script_hears_when_a_task_is_completed(make_api, tmp_path, monkeypatch):
    monkeypatch.setenv("ASSISTANT_API_TOKEN", "should-not-reach-scripts-0000")
    script, heard = tmp_path / "hook.py", tmp_path / "heard.jsonl"
    script.write_text(HOOK_SCRIPT, encoding="utf-8")
    api = make_api(hooks=[{"name": "done-watcher", "events": ["task.completed"],
                           "command": [sys.executable, str(script), str(heard)]}])
    task = api.client.post(f"{V2}/tasks", json={"title": "Send charter"}).json()
    api.client.patch(f"{V2}/tasks/{task['id']}", json={"notes": "x"}, headers={"If-Match": '"1"'})
    api.client.post(f"{V2}/tasks/{task['id']}/complete", headers={"If-Match": '"2"'})

    lines = [json.loads(line) for line in heard.read_text(encoding="utf-8").splitlines()]
    assert lines == [{"event": "task.completed", "title": "Send charter", "secret_seen": False}]
    told = api.client.get(f"{V2}/hooks/deliveries").json()
    assert [(d["hook"], d["event"], d["status"]) for d in told] == [("done-watcher", "task.completed", "delivered")]


def test_a_failing_script_is_recorded_not_fatal(make_api):
    api = make_api(hooks=[{"name": "broken", "events": ["task.*"], "command": ["no-such-program-xyz"]}])
    assert api.client.post(f"{V2}/tasks", json={"title": "x"}).status_code == 201
    [delivery] = api.client.get(f"{V2}/hooks/deliveries", params={"hook": "broken"}).json()
    assert delivery["status"] == "failed" and "could not start" in delivery["error"]
    assert api.client.get(f"{V2}/hooks").json() == [{"name": "broken", "events": ["task.*"], "timeout_seconds": 10}]


# ---------------- observability ----------------

def test_every_request_is_recorded_with_run_id_and_duration(api, isolated_run):
    response = api.client.post(f"{V2}/tasks", json={"title": "x"})
    api.client.get(f"{V2}/tasks/does-not-exist")
    entries = [e for e in observability.read_events(isolated_run.run_dir) if e["event"] == "http.request"]
    assert [(e["details"]["route"], e["details"]["status_code"]) for e in entries] == [
        ("/api/v2/tasks", 201), ("/api/v2/tasks/{record_id}", 404)]
    first = entries[0]
    assert first["run_id"] == isolated_run.run_id and first["ts"] and first["duration_ms"] >= 0
    assert first["details"]["request_id"] == response.headers["x-request-id"]


def test_a_crash_shows_nothing_internal(api, isolated_run, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("database password is hunter2")
    monkeypatch.setattr(api.services.tasks, "browse", explode)          # what the v2 list calls (UI M2)
    response = api.client.get(f"{V2}/tasks")
    assert response.status_code == 500 and "hunter2" not in response.text
    assert response.json()["error"]["code"] == "internal_error"
    [entry] = [e for e in observability.read_events(isolated_run.run_dir) if e["event"] == "http.request"]
    assert entry["status"] == "error"


# ---------------- nothing leaves the machine ----------------

def test_no_telemetry_can_be_sent(api):
    """FastAPI depends on the OpenTelemetry *API* package. Without an SDK and an exporter it is a
    no-op: nothing is recorded or sent. This test fails if either ever gets installed or configured."""
    import importlib.util

    from opentelemetry import trace

    api.client.get(f"{V2}/tasks")
    assert importlib.util.find_spec("opentelemetry.sdk") is None
    assert importlib.util.find_spec("opentelemetry.exporter") is None
    assert type(trace.get_tracer_provider()).__name__ in {"ProxyTracerProvider", "NoOpTracerProvider"}
