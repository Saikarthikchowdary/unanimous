"""The single live progress feed: one stream of numbered messages about everything that is going on
(jobs, uploads, reminders, briefings, schedules), so one open screen can show it all.

    {"seq": 42, "ts": "...", "topic": "job", "id": "17", "type": "progress", "data": {"done": 3, "total": 10}}

* Anyone may publish, from any thread (job workers, request handlers).
* Readers (the SSE endpoint, the WebSocket) subscribe from the web server's event loop.
* Every message gets the next number (seq). The last `buffer_size` messages are kept in memory, so
  a reader that reconnects says "I saw up to 41" (SSE Last-Event-ID) and gets what it missed.
  If it missed more than the buffer holds, it gets one "resync" message: re-read GET /activity.
* A slow reader never makes the publisher wait or memory grow: each reader has a bounded queue;
  when it overflows the reader's queue is emptied and it gets "resync" too.
* The feed is only for live progress. What happened is kept in the database (jobs, notifications,
  uploads), so nothing is lost when the app restarts and the numbers start again.
"""

import asyncio
import threading
from collections import deque
from datetime import UTC, datetime

RESYNC = "resync"


class Subscriber:
    def __init__(self, hub, loop: asyncio.AbstractEventLoop, topics, queue_size: int):
        self.hub = hub
        self.loop = loop
        self.topics = set(topics) if topics else None
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=queue_size)
        self.dropped = 0

    def wants(self, message: dict) -> bool:
        return message["type"] == RESYNC or self.topics is None or message["topic"] in self.topics

    def offer(self, message: dict) -> None:
        """Called from any thread."""
        if self.wants(message):
            self.loop.call_soon_threadsafe(self._put, message)

    def _put(self, message: dict) -> None:                  # runs in the event loop
        if self.queue.full():
            self.dropped += self.queue.qsize()
            while not self.queue.empty():
                self.queue.get_nowait()
            message = self.hub.resync_message("this reader fell behind")
        self.queue.put_nowait(message)

    async def get(self, timeout: float | None = None) -> dict | None:
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except asyncio.TimeoutError:
            return None

    def close(self) -> None:
        self.hub.unsubscribe(self)


class ProgressHub:
    def __init__(self, buffer_size: int = 1000):
        self._lock = threading.Lock()
        self._seq = 0
        self._buffer: deque = deque(maxlen=buffer_size)
        self._subscribers: set[Subscriber] = set()

    @property
    def last_seq(self) -> int:
        with self._lock:
            return self._seq

    def publish(self, topic: str, item_id, event_type: str, data: dict | None = None) -> dict:
        with self._lock:
            self._seq += 1
            message = {"seq": self._seq, "ts": datetime.now(UTC).isoformat(), "topic": topic,
                       "id": None if item_id is None else str(item_id), "type": event_type, "data": data or {}}
            self._buffer.append(message)
            subscribers = list(self._subscribers)
        for subscriber in subscribers:
            try:
                subscriber.offer(message)
            except RuntimeError:                             # its event loop is gone: forget it
                self.unsubscribe(subscriber)
        return message

    def resync_message(self, reason: str) -> dict:
        return {"seq": self.last_seq, "ts": datetime.now(UTC).isoformat(), "topic": "feed", "id": None,
                "type": RESYNC, "data": {"reason": reason, "hint": "read GET /api/v2/activity again"}}

    def since(self, after: int | None) -> tuple[list[dict], bool]:
        """Messages after number `after`, and whether some were already forgotten (gap)."""
        with self._lock:
            messages = list(self._buffer)
            last = self._seq
        if after is None:
            return [], False
        if after > last:                 # numbers from before a restart: start again from the snapshot
            return [], True
        missed = [m for m in messages if m["seq"] > after]
        oldest = messages[0]["seq"] if messages else last + 1
        return missed, after < oldest - 1

    def subscribe(self, loop: asyncio.AbstractEventLoop, topics=None, queue_size: int = 500) -> Subscriber:
        subscriber = Subscriber(self, loop, topics, queue_size)
        with self._lock:
            self._subscribers.add(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        with self._lock:
            self._subscribers.discard(subscriber)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)
