"""Small helpers shared by the M4 tests."""

import time
from datetime import datetime
from zoneinfo import ZoneInfo

from assistant.observability import read_events

IST = ZoneInfo("Asia/Kolkata")
V2 = "/api/v2"


def ist(year, month, day, hour=0, minute=0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=IST)


def recorded(recorder, event: str | None = None) -> list[dict]:
    """Observability entries of this test's run (optionally only one event name)."""
    entries = read_events(recorder.run_dir)
    return [e for e in entries if event is None or e["event"] == event]


def wait_until(condition, timeout: float = 10.0, every: float = 0.02):
    """Poll until condition() is truthy (real threads in the background); return its value."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(every)
    raise AssertionError(f"not true within {timeout} s")
