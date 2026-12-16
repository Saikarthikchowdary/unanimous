"""Sending output bit by bit, and the one live feed - over Server-Sent Events and a WebSocket.

Two kinds of stream:
* ANSWER streams: a long answer sent piece by piece (M4: the briefing, word by word; M5: "chat",
  an assistant's answer as the model writes it). The client can stop it: close the connection (SSE, WebSocket) or send
  {"type": "stop"} (WebSocket). Then the producer is really stopped - not just ignored - and
  stream.finished is recorded with reason "stopped" and how many pieces were sent.
* The FEED (assistant/progress.py): numbered messages about everything going on.

Server-Sent Events (plain HTTP, the token in the Authorization header like every request):
    GET /api/v2/feed              id: 42 / event: job.progress / data: {...}
    GET /api/v2/briefing/stream   event: chunk / data: {"n": 1, "text": "Briefing "}  ...  event: done

WebSocket /api/v2/ws (one connection for everything; browsers cannot send headers here):
    -> {"type": "auth", "token": "..."}            first message, unless an Authorization header was sent
    <- {"type": "ready", "seq": 41}
    -> {"type": "subscribe", "topics": ["job", "upload"], "after": 41}
    <- {"type": "feed", "message": {"seq": 42, "topic": "job", "type": "progress", ...}}
    -> {"type": "stream", "id": "s1", "source": "briefing", "params": {"pace_ms": 40}}
    <- {"type": "chunk", "id": "s1", "n": 1, "text": "Briefing "} ...
    -> {"type": "stream", "id": "c1", "source": "chat",
        "params": {"assistant": "calendar", "message": "move my 3pm", "conversation_id": "..."}}
    <- {"type": "chunk", "id": "c1", ...} ... {"type": "done", "id": "c1", "chunks": 9, "result": {...}}
    -> {"type": "stop", "id": "s1"}
    <- {"type": "stopped", "id": "s1", "chunks": 12}
Safety: the Host must be local; an Origin header, if present, must be a local page (a website open
in the browser cannot use this socket); the token must arrive within 5 seconds; messages over 64 KB
are refused. WebSockets do not follow the browser's CORS rules, which is why these checks exist.
"""

import asyncio
import hmac
import json
import logging
import threading
import time
from urllib.parse import urlsplit

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from assistant import observability
from assistant.api.security import host_is_local
from assistant.progress import RESYNC
from assistant.services.errors import ServiceError

logger = logging.getLogger(__name__)

AUTH_TIMEOUT_SECONDS = 5
MAX_MESSAGE_CHARS = 64 * 1024
MAX_STREAMS_PER_SOCKET = 4


# ---------------- answer sources ----------------

async def briefing_source(services, params: dict):
    """The briefing, word by word: a long answer that arrives bit by bit."""
    pace = min(1000, max(0, int(params.get("pace_ms", 40)))) / 1000
    day = params.get("date")
    if day is not None:
        from datetime import date
        day = date.fromisoformat(day)
    briefing = await run_in_threadpool(services.briefing.compose, services.clock.now(), None, None, None, day)
    produced = 0
    try:
        for line in briefing["lines"]:
            words = line.split(" ")
            for index, word in enumerate(words):
                produced += 1
                yield word + (" " if index < len(words) - 1 else "\n")
                if pace:
                    await asyncio.sleep(pace)
    finally:
        # Runs when the stream ends OR is stopped: proof the producer stopped working.
        observability.record("stream.producer_closed", source="briefing", produced=produced)


async def chat_source(services, params: dict):
    """M5: an assistant's answer, piece by piece as the model writes it. The turn runs in a worker
    thread (model calls are slow and blocking); closing the stream sets `cancel`, which the gateway
    checks between pieces - so the model call is really stopped, not just ignored. The finished
    turn (message id, cost, model, actions) is left in params["_result"] for the "done" message."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    cancel = threading.Event()

    def push(item) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, item)

    def work() -> None:
        try:
            result = services.assistants.chat(
                params.get("assistant", "general"), params.get("message", ""), params.get("conversation_id"),
                model=params.get("model"), confirm_model=bool(params.get("confirm_model")),
                on_chunk=lambda text: push(("chunk", text)), cancel=cancel)
            push(("done", result))
        except Exception as exc:                                  # noqa: BLE001 - re-raised below
            push(("error", exc))

    loop.run_in_executor(None, work)
    produced = 0
    try:
        while True:
            kind, value = await queue.get()
            if kind == "chunk":
                produced += 1
                yield value
            elif kind == "done":
                params["_result"] = value
                return
            else:
                raise value
    finally:
        cancel.set()                    # stopped or finished: the gateway stops at its next piece
        observability.record("stream.producer_closed", source="chat", produced=produced)


SOURCES = {"briefing": briefing_source, "chat": chat_source}


# ---------------- Server-Sent Events ----------------

def sse(event: str, data: dict, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


async def answer_events(request, services, source: str, params: dict):
    """SSE for an answer stream. Stops producing as soon as the client goes away."""
    started, chunks, finished = time.perf_counter(), 0, False
    observability.record("stream.started", stream=source, transport="sse")
    producer = SOURCES[source](services, params)
    try:
        async for text in producer:
            if await request.is_disconnected():
                break
            chunks += 1
            yield sse("chunk", {"n": chunks, "text": text})
        else:
            finished = True
            yield sse("done", {"chunks": chunks, **({"result": params["_result"]} if "_result" in params else {})})
    except ServiceError as exc:                  # e.g. no model could answer: say so in the stream
        yield sse("error", {"code": exc.code, "message": exc.message, "details": exc.details})
    finally:
        await _close(producer)
        observability.record("stream.finished", duration_ms=(time.perf_counter() - started) * 1000, stream=source,
                             transport="sse", chunks=chunks, reason="completed" if finished else "stopped")


async def _close(producer) -> None:
    try:
        await producer.aclose()
    except (RuntimeError, asyncio.CancelledError):
        pass                                     # already closed by the cancellation


async def feed_events(request, hub, topics, after: int | None, max_events: int | None, heartbeat: float):
    """SSE for the feed: first what the client missed (after = Last-Event-ID), then live messages.
    A comment line every `heartbeat` seconds keeps proxies and the client from timing out."""
    subscriber = hub.subscribe(asyncio.get_running_loop(), topics)   # before reading missed ones: no gap
    sent, last = 0, after or 0
    observability.record("stream.started", stream="feed", transport="sse", after=after)
    try:
        missed, gap = hub.since(after)
        if gap:
            yield sse("feed.resync", hub.resync_message("some messages were already forgotten"), hub.last_seq)
            sent += 1
            if max_events and sent >= max_events:
                return
        for message in missed:
            if subscriber.wants(message):
                yield sse(f"{message['topic']}.{message['type']}", message, message["seq"])
                last, sent = message["seq"], sent + 1
                if max_events and sent >= max_events:
                    return
        while not await request.is_disconnected():
            message = await subscriber.get(timeout=heartbeat)
            if message is None:
                yield ": still here\n\n"
                continue
            if message["type"] != RESYNC and message["seq"] <= last:
                continue                             # already sent from the missed list
            yield sse(f"{message['topic']}.{message['type']}", message, message["seq"])
            last, sent = max(last, message["seq"]), sent + 1
            if max_events and sent >= max_events:
                return
    finally:
        subscriber.close()
        observability.record("stream.finished", stream="feed", transport="sse", messages=sent)


# ---------------- WebSocket ----------------

def origin_is_local(origin: str) -> bool:
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and host_is_local(parts.netloc)


def _token_ok(sent: str | None, expected: str) -> bool:
    return bool(sent) and hmac.compare_digest(sent.encode(), expected.encode())


class _Socket:
    """One WebSocket connection: its feed subscription and its running answer streams."""

    def __init__(self, websocket: WebSocket):
        self.ws = websocket
        self.services = websocket.app.state.services
        self.lock = asyncio.Lock()
        self.feed_task: asyncio.Task | None = None
        self.subscriber = None
        self.streams: dict[str, asyncio.Task] = {}
        self.chunks: dict[str, int] = {}

    async def send(self, message: dict) -> None:
        async with self.lock:
            await self.ws.send_text(json.dumps(message, ensure_ascii=False, default=str))

    async def error(self, message: str, stream_id=None) -> None:
        await self.send({"type": "error", "id": stream_id, "message": message})

    # -- feed --
    async def subscribe(self, topics, after) -> None:
        await self.unsubscribe()
        hub = self.services.hub
        self.subscriber = hub.subscribe(asyncio.get_running_loop(), topics)
        self.feed_task = asyncio.create_task(self._forward(self.subscriber, after))

    async def _forward(self, subscriber, after) -> None:
        hub = self.services.hub
        last = after or 0
        missed, gap = hub.since(after)
        if gap:
            await self.send({"type": "feed", "message": hub.resync_message("some messages were already forgotten")})
        for message in missed:
            if subscriber.wants(message):
                await self.send({"type": "feed", "message": message})
                last = message["seq"]
        while True:
            message = await subscriber.get()
            if message["type"] != RESYNC and message["seq"] <= last:
                continue
            last = max(last, message["seq"])
            await self.send({"type": "feed", "message": message})

    async def unsubscribe(self) -> None:
        if self.feed_task is not None:
            self.feed_task.cancel()
            self.feed_task = None
        if self.subscriber is not None:
            self.subscriber.close()
            self.subscriber = None

    # -- answer streams --
    async def start_stream(self, stream_id: str, source: str, params: dict) -> None:
        if source not in SOURCES:
            return await self.error(f"unknown source {source!r}; known: {sorted(SOURCES)}", stream_id)
        if stream_id in self.streams:
            return await self.error("a stream with this id is already running", stream_id)
        if len(self.streams) >= MAX_STREAMS_PER_SOCKET:
            return await self.error(f"at most {MAX_STREAMS_PER_SOCKET} streams at once", stream_id)
        self.chunks[stream_id] = 0
        self.streams[stream_id] = asyncio.create_task(self._run_stream(stream_id, source, params))

    async def _run_stream(self, stream_id, source, params) -> None:
        started, reason = time.perf_counter(), "stopped"
        observability.record("stream.started", stream=source, transport="websocket")
        producer = SOURCES[source](self.services, params)
        try:
            async for text in producer:
                self.chunks[stream_id] += 1
                await self.send({"type": "chunk", "id": stream_id, "n": self.chunks[stream_id], "text": text})
            reason = "completed"
            await self.send({"type": "done", "id": stream_id, "chunks": self.chunks[stream_id],
                             **({"result": params["_result"]} if "_result" in params else {})})
        except asyncio.CancelledError:
            raise
        except Exception as exc:                                    # noqa: BLE001 - told to the client
            reason = "error"
            if not isinstance(exc, ServiceError):            # expected failures (no model left...) are not bugs
                logger.exception("stream %s failed", source)
            await self.error(getattr(exc, "message", None) or "the stream failed; see the log", stream_id)
        finally:
            await _close(producer)
            self.streams.pop(stream_id, None)
            observability.record("stream.finished", duration_ms=(time.perf_counter() - started) * 1000,
                                 stream=source, transport="websocket", chunks=self.chunks.get(stream_id, 0),
                                 reason=reason)

    async def stop_stream(self, stream_id: str) -> None:
        task = self.streams.get(stream_id)
        if task is None:
            return await self.error("no running stream with this id", stream_id)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)        # wait until the producer has stopped
        await self.send({"type": "stopped", "id": stream_id, "chunks": self.chunks.get(stream_id, 0)})

    async def close(self) -> None:
        await self.unsubscribe()
        tasks = list(self.streams.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _authenticate(websocket: WebSocket) -> bool:
    expected = websocket.app.state.api_token
    header = websocket.headers.get("authorization", "")
    if header.lower().startswith("bearer ") and _token_ok(header[7:].strip(), expected):
        return True
    try:
        first = json.loads(await asyncio.wait_for(websocket.receive_text(), AUTH_TIMEOUT_SECONDS))
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect, KeyError):
        return False
    return isinstance(first, dict) and first.get("type") == "auth" and _token_ok(first.get("token"), expected)


def install_websocket(app) -> None:
    @app.websocket("/api/v2/ws")
    async def websocket_endpoint(websocket: WebSocket):
        client = websocket.client.host if websocket.client else "unknown"
        origin = websocket.headers.get("origin")
        if not host_is_local(websocket.headers.get("host")) or (origin is not None and not origin_is_local(origin)):
            observability.record("ws.refused", "error", client=client, reason="host or origin not local")
            await websocket.close(code=1008)
            return
        await websocket.accept()
        if not await _authenticate(websocket):
            observability.record("ws.refused", "error", client=client, reason="missing or wrong token")
            try:
                await websocket.send_text(json.dumps({"type": "error", "message": "missing or wrong API token"}))
                await websocket.close(code=1008)
            except (WebSocketDisconnect, RuntimeError):
                pass
            return
        socket = _Socket(websocket)
        started = time.perf_counter()
        observability.record("ws.connected", client=client)
        await socket.send({"type": "ready", "seq": socket.services.hub.last_seq})
        try:
            while True:
                text = await websocket.receive_text()
                if len(text) > MAX_MESSAGE_CHARS:
                    await socket.error(f"message too large (max {MAX_MESSAGE_CHARS} characters)")
                    continue
                try:
                    message = json.loads(text)
                    kind = message.get("type")
                except (ValueError, AttributeError):
                    await socket.error("send JSON objects, e.g. {\"type\": \"ping\"}")
                    continue
                if kind == "ping":
                    await socket.send({"type": "pong"})
                elif kind == "subscribe":
                    topics = message.get("topics")
                    after = message.get("after")
                    if (topics is not None and not isinstance(topics, list)) or (after is not None and not isinstance(after, int)):
                        await socket.error("subscribe: topics must be a list, after a number")
                        continue
                    await socket.subscribe(topics, after)
                elif kind == "unsubscribe":
                    await socket.unsubscribe()
                elif kind == "stream":
                    params = message.get("params") or {}
                    if not isinstance(params, dict) or not isinstance(message.get("id"), str):
                        await socket.error("stream: needs an id (text) and params (an object)")
                        continue
                    await socket.start_stream(message["id"], message.get("source", ""), params)
                elif kind == "stop":
                    await socket.stop_stream(message.get("id"))
                else:
                    await socket.error(f"unknown message type {kind!r}")
        except WebSocketDisconnect:
            pass
        finally:
            await socket.close()
            observability.record("ws.closed", duration_ms=(time.perf_counter() - started) * 1000, client=client)
