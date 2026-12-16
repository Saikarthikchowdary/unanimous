import json
import re
import time
from datetime import UTC, datetime

import pytest

from assistant import observability
from assistant.observability import Recorder, list_runs, read_events, summarize_run
from tests.conftest import FAKE_KEY


def test_run_folder_layout_is_date_then_run_id(tmp_path):
    recorder = Recorder(tmp_path / "runs", command="demo")

    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{8}", recorder.run_id)
    assert recorder.run_dir.parent.parent == tmp_path / "runs"
    assert recorder.run_dir.parent.name == recorder.run_id[:4] + "-" + recorder.run_id[4:6] + "-" + recorder.run_id[6:8]
    info = json.loads((recorder.run_dir / "run.json").read_text(encoding="utf-8"))
    assert info["run_id"] == recorder.run_id
    assert (tmp_path / "runs" / "latest.txt").read_text() == recorder.run_dir.relative_to(tmp_path / "runs").as_posix()


def test_every_entry_has_the_required_fields(tmp_path):
    recorder = Recorder(tmp_path / "runs")
    recorder.record("llm.call", duration_ms=12.345, cost_usd=0.002, model="test-model")

    [entry] = read_events(recorder.run_dir)
    assert set(entry) == {"ts", "run_id", "event", "status", "duration_ms", "cost_usd", "details"}
    assert entry["status"] == "ok"
    assert entry["duration_ms"] == 12.35
    assert entry["cost_usd"] == 0.002
    assert entry["ts"].endswith("+00:00")


def test_track_records_duration_and_success(tmp_path):
    recorder = Recorder(tmp_path / "runs")
    with recorder.track("work", item="note") as extra:
        time.sleep(0.01)
        extra["cost_usd"] = 0.5

    [entry] = read_events(recorder.run_dir)
    assert entry["status"] == "ok"
    assert entry["duration_ms"] >= 10
    assert entry["cost_usd"] == 0.5
    assert entry["details"] == {"item": "note"}


def test_track_records_failure_and_reraises(tmp_path):
    recorder = Recorder(tmp_path / "runs")
    with pytest.raises(ZeroDivisionError):
        with recorder.track("divide"):
            1 / 0

    [entry] = read_events(recorder.run_dir)
    assert entry["status"] == "error"
    assert entry["details"]["error"] == "ZeroDivisionError"


def test_secrets_and_long_text_are_not_stored(tmp_path):
    recorder = Recorder(tmp_path / "runs")
    recorder.record("call", api_key=FAKE_KEY, note=f"used {FAKE_KEY}", pasted="y" * 5000)

    raw = recorder.events_file.read_text(encoding="utf-8")
    assert FAKE_KEY not in raw
    assert len(read_events(recorder.run_dir)[0]["details"]["pasted"]) < 400


def test_each_run_gets_its_own_id_and_folder(tmp_path):
    first = Recorder(tmp_path / "runs")
    second = Recorder(tmp_path / "runs")
    assert first.run_id != second.run_id
    assert first.run_dir != second.run_dir


def test_summary_counts_events_errors_and_cost(tmp_path):
    recorder = Recorder(tmp_path / "runs")
    recorder.record("a", cost_usd=0.25)
    recorder.record("b", status="error", cost_usd=0.5)
    recorder.record("c")

    summary = summarize_run(recorder.run_dir)
    assert summary == {"run_id": recorder.run_id, "events": 3, "errors": 1, "total_cost_usd": 0.75}
    assert list_runs(tmp_path / "runs")[0] == recorder.run_dir


def test_global_record_uses_the_current_run(isolated_run):
    observability.record("global.event")
    events = read_events(isolated_run.run_dir)
    assert [e["event"] for e in events] == ["run.started", "global.event"]
    assert observability.current_run_id() == isolated_run.run_id


def test_runs_started_in_the_same_instant_still_list_newest_first(tmp_path, monkeypatch):
    frozen = datetime(2026, 3, 2, 10, 15, tzinfo=UTC)          # Windows' clock often repeats a time

    class StoppedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(observability, "datetime", StoppedClock)
    recorders = [Recorder(tmp_path / "runs") for _ in range(20)]
    assert list_runs(tmp_path / "runs", last=20) == [r.run_dir for r in reversed(recorders)]
