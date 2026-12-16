"""The observability recorder: one global component that records what the system does.

Layout on disk (one folder per run, grouped by the UTC date the run started):

    <data_dir>/runs/
        latest.txt                      <- relative path of the newest run folder
        2026-03-02/
            20260302T101500Z-a1b2c3d4/  <- the run id
                run.json                <- who/what/when this run was
                events.jsonl            <- one JSON line per recorded event
"""

import json
import os
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from assistant.redact import redact, redact_text, shorten

STATUS_OK = "ok"
STATUS_ERROR = "error"


def new_run_id(now: datetime | None = None) -> str:
    """Sortable by time, unique thanks to the random suffix."""
    now = now or datetime.now(UTC)
    return f"{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"


def _clean_details(details: dict) -> dict:
    """Mask secrets and shorten long text so records stay small and safe."""
    cleaned = redact(details)
    return {k: shorten(v) if isinstance(v, str) else v for k, v in cleaned.items()}


_last_start: datetime | None = None
_start_lock = threading.Lock()


def _next_start_time() -> datetime:
    """Now, but always later than the previous run's start in this process.

    Windows' clock often returns the same time twice in a row; two runs started in the same
    instant would then tie, and "newest first" (list_runs) could pick the wrong one.
    """
    global _last_start
    with _start_lock:
        now = datetime.now(UTC)
        if _last_start is not None and now <= _last_start:
            now = _last_start + timedelta(microseconds=1)
        _last_start = now
        return now


class Recorder:
    def __init__(self, runs_dir: Path, command: str = ""):
        started = _next_start_time()
        self.run_id = new_run_id(started)
        self.runs_dir = Path(runs_dir)
        self.run_dir = self.runs_dir / f"{started:%Y-%m-%d}" / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.events_file = self.run_dir / "events.jsonl"
        self._lock = threading.Lock()

        info = {
            "run_id": self.run_id,
            "started_at": started.isoformat(),
            "command": redact_text(command),
            "pid": os.getpid(),
            "python": sys.version.split()[0],
        }
        (self.run_dir / "run.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        (self.runs_dir / "latest.txt").write_text(
            self.run_dir.relative_to(self.runs_dir).as_posix(), encoding="utf-8"
        )

    def record(self, event: str, status: str = STATUS_OK, duration_ms: float | None = None,
               cost_usd: float | None = None, **details) -> dict:
        entry = {
            "ts": datetime.now(UTC).isoformat(),
            "run_id": self.run_id,
            "event": event,
            "status": status,
            "duration_ms": None if duration_ms is None else round(duration_ms, 2),
            "cost_usd": cost_usd,
            "details": _clean_details(details),
        }
        line = json.dumps(entry, ensure_ascii=False, default=str)
        with self._lock:
            with self.events_file.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        return entry

    @contextmanager
    def track(self, event: str, **details):
        """Time a block of work and record it as ok or error.

        The block may add extra facts, e.g. ``extra["cost_usd"] = 0.002``.
        """
        extra: dict = {}
        start = time.perf_counter()
        try:
            yield extra
        except Exception as exc:
            elapsed = (time.perf_counter() - start) * 1000
            self.record(event, STATUS_ERROR, elapsed, extra.pop("cost_usd", None),
                        error=type(exc).__name__, error_message=str(exc), **details, **extra)
            raise
        elapsed = (time.perf_counter() - start) * 1000
        self.record(event, STATUS_OK, elapsed, extra.pop("cost_usd", None), **details, **extra)


def read_events(run_dir: Path) -> list[dict]:
    events_file = Path(run_dir) / "events.jsonl"
    if not events_file.exists():
        return []
    with events_file.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def summarize_run(run_dir: Path) -> dict:
    events = read_events(run_dir)
    costs = [e["cost_usd"] for e in events if e.get("cost_usd") is not None]
    return {
        "run_id": Path(run_dir).name,
        "events": len(events),
        "errors": sum(1 for e in events if e["status"] == STATUS_ERROR),
        "total_cost_usd": round(sum(costs), 6),
    }


def _started_at(run_dir: Path) -> str:
    try:
        return json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["started_at"]
    except (OSError, ValueError, KeyError):
        return ""


def list_runs(runs_dir: Path, last: int = 10) -> list[Path]:
    """Newest first, by the exact start time saved in run.json.

    (Sorting by folder name is not enough: two runs in the same second
    would then be ordered by their random suffix.)
    """
    run_dirs = [p for p in Path(runs_dir).glob("*/*") if p.is_dir()]
    return sorted(run_dirs, key=_started_at, reverse=True)[:last]


# ---- the one global recorder the rest of the project uses ----

_recorder: Recorder | None = None


def start_run(runs_dir: Path, command: str = "") -> Recorder:
    global _recorder
    _recorder = Recorder(runs_dir, command)
    _recorder.record("run.started", command=command)
    return _recorder


def get_recorder() -> Recorder:
    if _recorder is None:
        raise RuntimeError("Observability not started: call start_run() first (bootstrap.start does it).")
    return _recorder


def current_run_id() -> str | None:
    return _recorder.run_id if _recorder else None


def record(event: str, status: str = STATUS_OK, duration_ms: float | None = None,
           cost_usd: float | None = None, **details) -> dict:
    return get_recorder().record(event, status, duration_ms, cost_usd, **details)


def track(event: str, **details):
    return get_recorder().track(event, **details)
