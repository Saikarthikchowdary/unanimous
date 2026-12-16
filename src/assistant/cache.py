"""Saving results for reuse, without ever showing out-of-date information.

The rule: a result is stored together with a FINGERPRINT of the data it was worked out from, and is
reused only while that fingerprint is still the same. There is no "keep for 5 minutes": a time
limit would show stale answers for up to 5 minutes, and the user expects to see a task the moment
it is saved.

A fingerprint is the change counter of each table the result was worked out from: the database
adds one to it on every insert, update and delete (triggers, migration 0004), whoever made the
change - the API, a job, or the CLI in another process. One cheap query. So: any change to the
data -> the next read recomputes; no change -> the saved result. (Timestamps are not used: two
saves can get the same time on Windows, and then a change would go unnoticed.)

Used for: expanding repeating events (calendar reads, clash hints, the briefing) and the briefing.
Hits and misses are recorded through observability (cache.hit / cache.miss with the time saved).
"""

import threading
import time
from collections import OrderedDict

from assistant import observability


class ResultCache:
    def __init__(self, max_entries: int = 256):
        self.max_entries = max_entries
        self._entries: OrderedDict = OrderedDict()           # key -> (fingerprint, value, cost_ms)
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get_or_compute(self, key, fingerprint, compute):
        """fingerprint: a function giving the current fingerprint of the data `compute` reads."""
        name = key[0] if isinstance(key, tuple) else str(key)
        current = fingerprint()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry[0] == current:
                self._entries.move_to_end(key)
                self.hits += 1
                observability.record("cache.hit", cache=name, saved_ms=round(entry[2], 2))
                return entry[1]
        started = time.perf_counter()
        value = compute()
        cost_ms = (time.perf_counter() - started) * 1000
        with self._lock:
            self.misses += 1
            self._entries[key] = (current, value, cost_ms)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
        observability.record("cache.miss", duration_ms=cost_ms, cache=name,
                             reason="changed" if entry is not None else "new")
        return value

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
