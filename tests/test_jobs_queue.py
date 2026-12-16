"""M4: the job queue - priorities, retries with growing waits, dead jobs, restarts, cancel, pause,
and the work limiter (real threads)."""

import threading
import time
from datetime import timedelta

import pytest

from assistant.clock import FakeClock
from assistant.jobs import JobCancelled, JobKind, PermanentJobError
from assistant.storage import open_store
from assistant.storage.jobs import retry_delay
from tests.m4_helpers import V2, ist, recorded, wait_until

START = ist(2026, 3, 6, 10, 0)


@pytest.fixture
def clocked(make_api):
    clock = FakeClock(START)
    api = make_api(clock=clock, job_retry_base_seconds=30, job_retry_max_seconds=3600)
    api.clock = clock
    api.jobs = api.services.jobs
    return api


def add_kind(api, name, handler, **options):
    api.jobs.registry.add(JobKind(name, handler, f"test kind {name}", **options))


# ---------------- order and retries ----------------

def test_higher_priority_runs_first_then_oldest(clocked):
    order = []
    add_kind(clocked, "t.note", lambda ctx: order.append(ctx.payload["n"]))
    clocked.jobs.enqueue("t.note", {"n": "low"}, priority=90)
    clocked.jobs.enqueue("t.note", {"n": "normal-1"}, priority=50)
    clocked.jobs.enqueue("t.note", {"n": "high"}, priority=10)
    clocked.jobs.enqueue("t.note", {"n": "normal-2"}, priority=50)
    clocked.jobs.run_due()
    assert order == ["high", "normal-1", "normal-2", "low"]


def test_failures_wait_longer_each_time_then_the_job_is_dead_and_shown(clocked, isolated_run):
    def always_fails(ctx):
        raise RuntimeError("the export server said no (api_key=sk-ant-SECRET-123456789)")

    add_kind(clocked, "t.flaky", always_fails, max_attempts=4)
    job, _ = clocked.jobs.enqueue("t.flaky", {})
    waits = []
    for attempt in range(1, 5):
        clocked.jobs.run_due()
        current = clocked.jobs.get(job["id"])
        assert current["attempts"] == attempt
        if attempt < 4:
            assert current["status"] == "queued"
            assert f"attempt {attempt} of 4 failed" in current["note"]
            waits.append((current["run_at"] - clocked.clock.now()).total_seconds())
            assert clocked.jobs.run_due() == 0                    # not due yet: the wait is respected
            clocked.clock.set(current["run_at"])
    # 30 s, 60 s, 120 s (each with a fixed +-20 % spread) - every wait longer than the one before
    assert waits == sorted(waits) and waits[0] < waits[1] < waits[2]
    for attempt, wait in enumerate(waits, start=1):
        assert wait == retry_delay(job["id"], attempt, 30, 3600).total_seconds()
        assert 0.8 * 30 * 2 ** (attempt - 1) <= wait <= 1.2 * 30 * 2 ** (attempt - 1)

    dead = clocked.jobs.get(job["id"])
    assert dead["status"] == "dead" and dead["note"] == "stopped after 4 attempts"
    assert "SECRET" not in dead["last_error"] and "***" in dead["last_error"]
    assert [a["outcome"] for a in dead["attempt_log"]] == ["retry", "retry", "retry", "dead"]
    assert all(a["error"] for a in dead["attempt_log"])
    # dealt with in a way the user can see: a notification, the feed, the log
    notes, _ = clocked.services.store.notifications.list_items(kind="job_dead")
    assert len(notes) == 1 and f"/jobs/{job['id']}/retry" in notes[0]["body"]
    assert len(recorded(isolated_run, "job.retry_scheduled")) == 3
    [entry] = recorded(isolated_run, "job.dead")
    assert entry["status"] == "error" and entry["details"]["kind"] == "t.flaky"


def test_an_error_that_retrying_cannot_fix_is_dead_at_once(clocked):
    def bad_input(ctx):
        raise PermanentJobError("the file is not a calendar")

    add_kind(clocked, "t.bad", bad_input, max_attempts=5)
    job, _ = clocked.jobs.enqueue("t.bad", {})
    clocked.jobs.run_due()
    dead = clocked.jobs.get(job["id"])
    assert dead["status"] == "dead" and dead["attempts"] == 1
    assert "will not go away" in dead["note"]


def test_user_retries_a_dead_job_after_fixing_the_cause(clocked):
    fixed = {"yes": False}

    def needs_fix(ctx):
        if not fixed["yes"]:
            raise PermanentJobError("missing folder")
        return {"ok": True}

    add_kind(clocked, "t.fixme", needs_fix)
    job, _ = clocked.jobs.enqueue("t.fixme", {})
    clocked.jobs.run_due()
    fixed["yes"] = True
    response = clocked.client.post(f"{V2}/jobs/{job['id']}/retry")
    assert response.status_code == 200 and response.json()["status"] == "queued"
    clocked.jobs.run_due()
    assert clocked.jobs.get(job["id"])["status"] == "succeeded"


def test_the_same_work_waits_in_the_queue_only_once(clocked, isolated_run):
    add_kind(clocked, "t.once", lambda ctx: None)
    first, created_1 = clocked.jobs.enqueue("t.once", {}, dedupe_key="report:march")
    again, created_2 = clocked.jobs.enqueue("t.once", {}, dedupe_key="report:march")
    assert created_1 and not created_2 and again["id"] == first["id"]
    assert len(recorded(isolated_run, "job.merged")) == 1
    clocked.jobs.run_due()
    later, created_3 = clocked.jobs.enqueue("t.once", {}, dedupe_key="report:march")
    assert created_3 and later["id"] != first["id"]                # finished work does not block new work


# ---------------- restarts ----------------

def test_the_queue_survives_a_restart(tmp_path):
    from assistant.services.container import build_services
    from assistant.settings import Settings

    db, backups = tmp_path / "q" / "assistant.db", tmp_path / "q" / "backups"
    settings = Settings(data_dir=tmp_path / "q")
    store = open_store(db, backups)
    services = build_services(settings, store, background_hooks=False)
    services.jobs.enqueue("maintenance.daily", {})
    store.close()

    store = open_store(db, backups)                               # "the next morning"
    services = build_services(settings, store, background_hooks=False)
    items, total = store.jobs.list_items("queued")
    assert total == 1 and items[0]["kind"] == "maintenance.daily"
    assert services.jobs.run_due() == 1
    assert store.jobs.get(items[0]["id"])["status"] == "succeeded"
    store.close()


def test_a_job_interrupted_by_a_crash_is_picked_up_again(clocked, isolated_run):
    runs = []
    add_kind(clocked, "t.work", lambda ctx: runs.append(ctx.attempt))
    job, _ = clocked.jobs.enqueue("t.work", {})
    # another process took it and then died: its lease is never renewed
    clocked.services.store.jobs.claim("crashed-process", clocked.clock.now(), 60)
    assert clocked.jobs.run_due() == 0                            # still leased: nobody touches it
    clocked.clock.advance(seconds=61)
    assert clocked.jobs.run_due() == 1
    final = clocked.jobs.get(job["id"])
    assert final["status"] == "succeeded" and runs == [2]
    assert [a["outcome"] for a in final["attempt_log"]] == ["interrupted", "succeeded"]
    assert recorded(isolated_run, "job.recovered")[0]["details"]["job_id"] == job["id"]


def test_a_job_that_crashes_the_app_every_time_ends_up_dead_not_looping(clocked):
    add_kind(clocked, "t.crashy", lambda ctx: None, max_attempts=2)
    job, _ = clocked.jobs.enqueue("t.crashy", {})
    store = clocked.services.store
    for _ in range(2):
        store.jobs.claim("crashing-process", clocked.clock.now(), 60)
        clocked.clock.advance(seconds=61)
        clocked.jobs.pool._look_after_leases(force=True)
    final = clocked.jobs.get(job["id"])
    assert final["status"] == "dead" and "interrupted" in final["last_error"]
    notes, _ = store.notifications.list_items(kind="job_dead")
    assert notes and notes[0]["job_id"] == job["id"]


# ---------------- cancel and pause ----------------

def test_cancel_a_waiting_job_and_a_running_one(clocked):
    steps = []

    def long_job(ctx):
        for step in range(100):
            ctx.stop_if_cancelled({"done": step})
            steps.append(step)
            if step == 3:
                clocked.client.post(f"{V2}/jobs/{ctx.id}/cancel")        # the user presses cancel
                time.sleep(0.25)                                         # next cancel check reads the db
        return {"done": 100}

    add_kind(clocked, "t.long", long_job)
    waiting, _ = clocked.jobs.enqueue("t.long", {}, run_at=clocked.clock.now() + timedelta(hours=1))
    response = clocked.client.post(f"{V2}/jobs/{waiting['id']}/cancel")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"

    running, _ = clocked.jobs.enqueue("t.long", {})
    clocked.jobs.run_due()
    stopped = clocked.jobs.get(running["id"])
    assert stopped["status"] == "cancelled" and stopped["result"]["done"] == len(steps) < 100
    assert clocked.client.post(f"{V2}/jobs/{running['id']}/cancel").status_code == 422   # already finished


def test_paused_kinds_wait_and_stay_paused_after_a_restart(clocked):
    ran = []
    add_kind(clocked, "t.bulk", lambda ctx: ran.append("bulk"))
    add_kind(clocked, "t.user", lambda ctx: ran.append("user"))
    assert clocked.client.post(f"{V2}/jobs/kinds/t.bulk/pause").status_code == 200
    clocked.jobs.enqueue("t.bulk", {})
    clocked.jobs.enqueue("t.user", {})
    clocked.jobs.run_due()
    assert ran == ["user"]
    assert "t.bulk" in clocked.services.store.jobs.paused_kinds()             # stored, not in memory
    kinds = {k["kind"]: k for k in clocked.client.get(f"{V2}/jobs/kinds").json()}
    assert kinds["t.bulk"]["paused"] is True
    clocked.client.post(f"{V2}/jobs/kinds/t.bulk/resume")
    clocked.jobs.run_due()
    assert ran == ["user", "bulk"]
    assert clocked.client.post(f"{V2}/jobs/kinds/no.such/pause").status_code == 404


def test_kinds_table_states_the_missed_work_rule_for_each_kind(api):
    kinds = {k["kind"]: k for k in api.client.get(f"{V2}/jobs/kinds").json()}
    assert kinds["reminder.fire"]["missed_once"] == "run_late"
    assert kinds["reminder.fire"]["missed_repeating"] == "merge"
    assert kinds["briefing.daily"]["missed_repeating"] == "merge"
    assert kinds["maintenance.daily"]["missed_repeating"] == "drop"
    assert all(k["why"] for k in kinds.values())


# ---------------- the work limiter (real threads) ----------------

class Gauge:
    """Counts how many handlers run at the same moment."""

    def __init__(self):
        self.lock = threading.Lock()
        self.now = self.most = self.done = 0

    def handler(self, seconds):
        def run(ctx):
            with self.lock:
                self.now += 1
                self.most = max(self.most, self.now)
            time.sleep(seconds)
            with self.lock:
                self.now -= 1
                self.done += 1
        return run


def test_at_most_job_workers_jobs_run_at_once_and_the_setting_is_live(make_api):
    api = make_api(job_workers=2)
    gauge = Gauge()
    api.services.jobs.registry.add(JobKind("t.slow", gauge.handler(0.15), "slow"))
    for _ in range(10):
        api.services.jobs.enqueue("t.slow", {})
    api.services.jobs.start()
    wait_until(lambda: gauge.done >= 4)
    assert gauge.most == 2
    api.holder["settings"] = api.holder["settings"].model_copy(update={"job_workers": 4})   # changed live
    for _ in range(12):
        api.services.jobs.enqueue("t.slow", {})
    wait_until(lambda: gauge.done == 22)
    assert gauge.most == 4
    api.services.jobs.stop()


def test_a_kind_limited_to_one_never_runs_twice_at_once(make_api):
    api = make_api(job_workers=4)
    gauge = Gauge()
    api.services.jobs.registry.add(JobKind("t.import", gauge.handler(0.05), "one at a time", concurrency=1))
    for _ in range(6):
        api.services.jobs.enqueue("t.import", {})
    api.services.jobs.start()
    wait_until(lambda: gauge.done == 6)
    api.services.jobs.stop()
    assert gauge.most == 1


def test_requests_stay_fast_while_a_burst_of_background_work_runs(make_api, isolated_run):
    api = make_api(job_workers=2)
    busy = Gauge()

    def heavy(ctx):                                  # CPU work, then waiting (like real jobs)
        sum(i * i for i in range(200_000))
        busy.handler(0.05)(ctx)

    api.services.jobs.registry.add(JobKind("t.heavy", heavy, "heavy"))
    for _ in range(200):
        api.services.jobs.enqueue("t.heavy", {})
    api.services.jobs.start()
    wait_until(lambda: busy.done >= 2)
    timings = []
    for n in range(20):
        started = time.perf_counter()
        response = api.client.post(f"{V2}/tasks", json={"title": f"typed while busy {n}"})
        timings.append(time.perf_counter() - started)
        assert response.status_code == 201
    api.services.jobs.stop(timeout=5)
    assert busy.most <= 2                           # the burst never took more than its share
    timings.sort()
    assert timings[len(timings) // 2] < 0.3 and timings[-1] < 2.0, timings     # blocked would be ~5 s
    starts = recorded(isolated_run, "job.started")
    assert starts and all("wait_ms" in e["details"] and "queued_ms" in e["details"] for e in starts)


def test_job_events_are_recorded_through_observability(clocked, isolated_run):
    add_kind(clocked, "t.ok", lambda ctx: {"fine": True})
    clocked.jobs.enqueue("t.ok", {})
    clocked.jobs.run_due()
    names = [e["event"] for e in recorded(isolated_run) if e["event"].startswith("job.")]
    assert names[:3] == ["job.enqueued", "job.started", "job.succeeded"]
    succeeded = recorded(isolated_run, "job.succeeded")[0]
    assert succeeded["duration_ms"] is not None and succeeded["details"]["kind"] == "t.ok"


def test_job_cancelled_exception_keeps_what_was_done(clocked):
    def stops_itself(ctx):
        raise JobCancelled({"kept": 3})

    add_kind(clocked, "t.stop", stops_itself)
    job, _ = clocked.jobs.enqueue("t.stop", {})
    clocked.jobs.run_due()
    assert clocked.jobs.get(job["id"])["result"] == {"kept": 3}
