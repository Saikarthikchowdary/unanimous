"""M4: output sent bit by bit that the client can stop, and one live feed carrying updates about
many things at once - over Server-Sent Events and a WebSocket."""

import asyncio
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from starlette.websockets import WebSocketDisconnect

from assistant.api import create_app
from assistant.progress import ProgressHub
from tests.conftest import API_TOKEN
from tests.m4_helpers import V2, recorded, wait_until


def sse_messages(text: str) -> list[dict]:
    """Parse a Server-Sent Events body into [{"id", "event", "data"}]."""
    messages = []
    for block in text.strip().split("\n\n"):
        fields = {}
        for line in block.split("\n"):
            if line.startswith(":") or ": " not in line:
                continue
            name, value = line.split(": ", 1)
            fields[name] = value
        if fields:
            fields["data"] = json.loads(fields["data"])
            messages.append(fields)
    return messages


# ---------------- the feed: many things on one connection ----------------

def test_the_feed_carries_jobs_uploads_and_reminders_together(api):
    hub = api.services.hub
    api.services.jobs.enqueue("maintenance.daily", {})
    api.client.post(f"{V2}/uploads", json={"filename": "a.txt", "size": 3, "workspace": "work"})
    hub.publish("reminder", "r1", "due", {"title": "Stretch"})
    body = api.client.get(f"{V2}/feed", params={"after": 0, "max_events": 3}).text
    messages = sse_messages(body)
    assert [m["event"] for m in messages] == ["job.queued", "upload.started", "reminder.due"]
    assert [int(m["id"]) for m in messages] == [1, 2, 3]


def test_a_reconnecting_reader_gets_only_what_it_missed(api):
    hub = api.services.hub
    for n in range(5):
        hub.publish("job", n, "progress", {"done": n})
    response = api.client.get(f"{V2}/feed", params={"max_events": 2}, headers={"Last-Event-ID": "3"})
    assert [int(m["id"]) for m in sse_messages(response.text)] == [4, 5]
    hub.publish("upload", "u", "started")
    filtered = api.client.get(f"{V2}/feed", params={"after": 0, "max_events": 1, "topics": ["upload"]})
    assert [m["event"] for m in sse_messages(filtered.text)] == ["upload.started"]


def test_after_a_restart_or_a_long_absence_the_reader_is_told_to_resync(api):
    body = api.client.get(f"{V2}/feed", params={"after": 999, "max_events": 1, "heartbeat": 0.05}).text
    assert sse_messages(body)[0]["event"] == "feed.resync"


def test_a_slow_reader_never_slows_the_publisher_or_grows_memory():
    hub = ProgressHub(buffer_size=50)

    async def scenario():
        reader = hub.subscribe(asyncio.get_running_loop(), queue_size=10)
        started = time.perf_counter()
        for n in range(1000):
            hub.publish("job", n, "progress", {"done": n})
        publish_time = time.perf_counter() - started
        await asyncio.sleep(0.05)                        # let the queued deliveries happen
        received = []
        while (message := await reader.get(timeout=0.01)) is not None:
            received.append(message)
        reader.close()
        return publish_time, received

    publish_time, received = asyncio.run(scenario())
    assert publish_time < 1.0
    assert len(received) <= 10 and any(m["type"] == "resync" for m in received)
    missed, gap = hub.since(0)
    assert gap and len(missed) == 50                    # older ones are forgotten, and that is said


# ---------------- WebSocket ----------------

def connect(api, **headers):
    """The test client sends Host: testserver on WebSockets; a real local client sends 127.0.0.1."""
    return api.client.websocket_connect(f"{V2}/ws", headers={"Host": "127.0.0.1:8765", **headers})


def test_websocket_streams_an_answer_and_really_stops_it(api, isolated_run):
    with connect(api, Authorization="Bearer nope") as ws:
        ws.send_json({"type": "auth", "token": API_TOKEN})
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "stream", "id": "s1", "source": "briefing", "params": {"pace_ms": 30}})
        pieces = [ws.receive_json() for _ in range(3)]
        assert [p["type"] for p in pieces] == ["chunk"] * 3 and pieces[0]["text"] == "Briefing "
        ws.send_json({"type": "stop", "id": "s1"})
        while (message := ws.receive_json())["type"] == "chunk":
            pass
        assert message["type"] == "stopped" and message["chunks"] >= 3
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
    total_words = sum(len(line.split(" ")) for line in api.services.briefing.compose(
        api.services.clock.now())["lines"])
    [finished] = recorded(isolated_run, "stream.finished")[:1]
    assert finished["details"]["reason"] == "stopped" and finished["details"]["chunks"] < total_words
    [closed] = recorded(isolated_run, "stream.producer_closed")
    assert closed["details"]["produced"] < total_words


def test_websocket_carries_the_feed(api):
    with connect(api) as ws:                                         # token in the Authorization header
        ready = ws.receive_json()
        ws.send_json({"type": "subscribe", "topics": ["job"], "after": ready["seq"]})
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"                  # subscribed before anything happens
        api.services.hub.publish("upload", "u1", "started")         # not asked for
        api.services.jobs.enqueue("maintenance.daily", {})
        message = ws.receive_json()
        assert message["type"] == "feed" and message["message"]["topic"] == "job"
        assert message["message"]["type"] == "queued"


def test_websocket_refuses_strangers(api):
    with connect(api, Authorization="") as ws:
        ws.send_json({"type": "auth", "token": "wrong-token-000000000"})
        assert ws.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):                       # a page from another website
        with connect(api, Origin="https://evil.example") as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):                       # DNS rebinding: a name that is not local
        with connect(api, Host="evil.example") as ws:
            ws.receive_json()
    with connect(api, Origin="http://localhost:8765") as ws:
        assert ws.receive_json()["type"] == "ready"


def test_websocket_explains_bad_messages(api):
    with connect(api) as ws:
        ws.receive_json()
        ws.send_text("not json")
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "stream", "id": "x", "source": "nothing"})
        assert "unknown source" in ws.receive_json()["message"]
        ws.send_json({"type": "stop", "id": "nope"})
        assert ws.receive_json()["type"] == "error"


# ---------------- a real server: closing the window stops the work ----------------

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live_server(api):
    port = free_port()
    app = create_app(api.services, lambda: api.holder["settings"], API_TOKEN)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    wait_until(lambda: server.started)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


def test_closing_the_connection_halfway_stops_the_answer(live_server, api, isolated_run):
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    with httpx.Client(base_url=live_server, headers=headers, timeout=10) as client:
        with client.stream("GET", f"{V2}/briefing/stream", params={"pace_ms": 50}) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            lines = response.iter_lines()
            chunks = 0
            for line in lines:
                if line.startswith("event: chunk"):
                    chunks += 1
                if chunks == 3:
                    break                                       # Lena closes the window
    finished = wait_until(lambda: recorded(isolated_run, "stream.finished"))
    assert finished[0]["details"]["reason"] == "stopped"
    closed = wait_until(lambda: recorded(isolated_run, "stream.producer_closed"))
    total_words = sum(len(line.split(" ")) for line in api.services.briefing.compose(
        api.services.clock.now())["lines"])
    assert closed[0]["details"]["produced"] < total_words


def test_the_live_server_answers_while_jobs_and_a_stream_run(live_server, api):
    from assistant.jobs import JobKind

    def busy(ctx):
        sum(i * i for i in range(300_000))
        time.sleep(0.05)

    api.services.jobs.registry.add(JobKind("t.busy", busy, "busy"))
    for _ in range(100):
        api.services.jobs.enqueue("t.busy", {})
    api.services.jobs.start()
    headers = {"Authorization": f"Bearer {API_TOKEN}"}
    with httpx.Client(base_url=live_server, headers=headers, timeout=10) as client, \
            client.stream("GET", f"{V2}/feed", params={"heartbeat": 0.2}) as feed:
        assert feed.status_code == 200
        timings = []
        with httpx.Client(base_url=live_server, headers=headers, timeout=10) as other:
            for n in range(15):
                started = time.perf_counter()
                assert other.get(f"{V2}/tasks").status_code == 200
                timings.append(time.perf_counter() - started)
    api.services.jobs.stop(timeout=5)
    timings.sort()
    assert timings[len(timings) // 2] < 0.3 and timings[-1] < 2.0, timings      # blocked would be seconds
