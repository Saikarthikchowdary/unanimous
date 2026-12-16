"""The workers, and the work limiter that keeps background work from crowding out the user.

* At most `job_workers` jobs run at once (a live setting: change it and the next claim obeys it),
  and at most `concurrency` of one kind (e.g. one big import at a time).
* Jobs run in their OWN threads. Web requests are served by the web server's threads and event
  loop, which jobs never use, so a burst of 500 queued jobs still only occupies `job_workers`
  threads and the API keeps answering. Jobs write in short transactions (SQLite WAL: readers are
  never blocked; a writer waits at most busy_timeout), so they never hold the database for long.
* One dispatcher thread claims jobs; it sleeps until the next job is due, or until woken by a new job.
* While a job runs, its lease is renewed. If this process dies, the leases run out and the next
  start (or another process) picks the jobs up again.

Tests and the demonstration use run_once()/run_until_idle(): the same code, in the caller's thread.
"""

import logging
import os
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from assistant import observability
from assistant.jobs.context import JobContext
from assistant.jobs.kinds import JobCancelled, PermanentJobError
from assistant.storage.jobs import DEAD, clean_error

logger = logging.getLogger(__name__)

MAX_THREADS = 16                     # the job_workers setting can be raised live up to this


class WorkerPool:
    def __init__(self, system):
        self.system = system
        self.owner = f"{socket.gethostname()[:40]}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        self._active: dict[int, str] = {}           # job id -> kind, for jobs running in this process
        self._cond = threading.Condition()
        self._stopping = threading.Event()
        self._dispatcher: threading.Thread | None = None
        self._executor: ThreadPoolExecutor | None = None
        self._last_lease_check = 0.0

    # ---------------- limits ----------------

    def limit(self) -> int:
        return max(1, min(MAX_THREADS, self.system.settings().job_workers))

    def _full_kinds(self) -> list[str]:
        """Kinds that already run as many jobs as they may."""
        counts: dict[str, int] = {}
        for kind in self._active.values():
            counts[kind] = counts.get(kind, 0) + 1
        full = []
        for name, count in counts.items():
            kind = self.system.registry.get(name)
            if kind and kind.concurrency is not None and count >= kind.concurrency:
                full.append(name)
        return full

    @property
    def running(self) -> list[int]:
        with self._cond:
            return list(self._active)

    def _claim(self, exclude=()) -> dict | None:
        with self._cond:
            if len(self._active) >= self.limit():
                return None
            job = self.system.store.jobs.claim(self.owner, self.system.clock.now(),
                                               self.system.settings().job_lease_seconds,
                                               [*self._full_kinds(), *exclude])
            if job is not None:
                self._active[job["id"]] = job["kind"]
            return job

    def _release(self, job_id: int) -> None:
        with self._cond:
            self._active.pop(job_id, None)
            self._cond.notify_all()

    # ---------------- running in the caller's thread (tests, demo) ----------------

    def run_once(self, only_kind: str | None = None) -> dict | None:
        """Claim one due job and run it here. Returns the finished job, or None if nothing was due.
        only_kind: run only jobs of this kind (the CLI indexes documents without firing reminders)."""
        exclude = [k.name for k in self.system.registry.all() if k.name != only_kind] if only_kind else ()
        job = self._claim(exclude)
        if job is None:
            return None
        try:
            return self._run(job)
        finally:
            self._release(job["id"])

    def run_until_idle(self, max_jobs: int = 10_000, only_kind: str | None = None) -> int:
        done = 0
        while done < max_jobs and self.run_once(only_kind) is not None:
            done += 1
        return done

    # ---------------- running one job ----------------

    def _run(self, job: dict) -> dict | None:
        system = self.system
        kind = system.registry.get(job["kind"])
        started = time.perf_counter()
        queued_ms = (job["started_at"] - job["created_at"]).total_seconds() * 1000
        late_ms = max(0.0, (job["started_at"] - job["run_at"]).total_seconds() * 1000)
        observability.record("job.started", job_id=job["id"], kind=job["kind"], attempt=job["attempts"],
                             wait_ms=round(late_ms, 1), queued_ms=round(queued_ms, 1), worker=self.owner)
        system.hub.publish("job", job["id"], "started", {"kind": job["kind"], "attempt": job["attempts"]})
        try:
            if kind is None:
                raise PermanentJobError(f"no handler for job kind '{job['kind']}'")
            result = kind.handler(JobContext(system, job)) or {}
        except JobCancelled as exc:
            finished = system.store.jobs.mark_cancelled(job["id"], self.owner, system.clock.now(), exc.result)
            self._record(job, "job.cancelled", started, result=exc.result)
            system.hub.publish("job", job["id"], "cancelled", {"kind": job["kind"], "result": exc.result})
            return finished
        except Exception as exc:                                   # noqa: BLE001 - every failure is recorded
            return self._failed(job, exc, isinstance(exc, PermanentJobError), started)
        finished = system.store.jobs.succeed(job["id"], self.owner, system.clock.now(), result)
        if finished is None:
            self._record(job, "job.lease_lost", started, status="error")
            return None
        self._record(job, "job.succeeded", started)
        system.hub.publish("job", job["id"], "succeeded", {"kind": job["kind"], "result": result})
        return finished

    def _failed(self, job: dict, exc: Exception, permanent: bool, started: float) -> dict | None:
        system = self.system
        settings = system.settings()
        error = clean_error(exc)
        updated = system.store.jobs.fail(job["id"], self.owner, system.clock.now(), exc, permanent=permanent,
                                         base_seconds=settings.job_retry_base_seconds,
                                         max_seconds=settings.job_retry_max_seconds)
        if updated is None:
            self._record(job, "job.lease_lost", started, status="error", error=error)
            return None
        if updated["status"] == DEAD:
            logger.error("job %s (%s) is dead after %s attempt(s): %s", job["id"], job["kind"],
                         updated["attempts"], error)
            self._record(job, "job.dead", started, status="error", error=error, permanent=permanent)
            system.hub.publish("job", job["id"], "dead", {"kind": job["kind"], "error": error})
            system.on_dead(updated)
        else:
            wait_s = (updated["run_at"] - system.clock.now()).total_seconds()
            logger.warning("job %s (%s) attempt %s failed, retry in %.0f s: %s", job["id"], job["kind"],
                           updated["attempts"], wait_s, error)
            self._record(job, "job.retry_scheduled", started, status="error", error=error,
                         retry_in_s=round(wait_s, 1), next_attempt=updated["attempts"] + 1)
            system.hub.publish("job", job["id"], "retry", {"kind": job["kind"], "error": error,
                                                           "retry_at": updated["run_at"].isoformat()})
        return updated

    @staticmethod
    def _record(job: dict, event: str, started: float, status: str = "ok", **details) -> None:
        observability.record(event, status, (time.perf_counter() - started) * 1000, job_id=job["id"],
                             kind=job["kind"], attempt=job["attempts"], **details)

    # ---------------- running in background threads (assistant serve) ----------------

    def start(self) -> None:
        if self._dispatcher is not None:
            return
        self._stopping.clear()
        self._executor = ThreadPoolExecutor(max_workers=MAX_THREADS, thread_name_prefix="job")
        self._dispatcher = threading.Thread(target=self._dispatch_loop, name="job-dispatcher", daemon=True)
        self._dispatcher.start()

    def wake(self) -> None:
        with self._cond:
            self._cond.notify_all()

    def stop(self, timeout: float = 10.0) -> None:
        """Stop taking new jobs and wait (up to `timeout`) for the running ones. Jobs still running
        after that keep their lease; it runs out and the next start picks them up again."""
        if self._dispatcher is None:
            return
        self._stopping.set()
        self.wake()
        self._dispatcher.join(timeout)
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._active and time.monotonic() < deadline:
                self._cond.wait(0.1)
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._dispatcher = None

    def _dispatch_loop(self) -> None:
        self._look_after_leases(force=True)
        while not self._stopping.is_set():
            try:
                self._look_after_leases()
                while not self._stopping.is_set():
                    job = self._claim()
                    if job is None:
                        break
                    self._executor.submit(self._run_in_thread, job)
                self._sleep_until_next_job()
            except Exception:                                      # never let the dispatcher die
                logger.exception("job dispatcher problem; trying again in a second")
                self._stopping.wait(1.0)

    def _run_in_thread(self, job: dict) -> None:
        try:
            self._run(job)
        except Exception:                                          # the job is recovered via its lease
            logger.exception("job %s crashed the worker", job["id"])
        finally:
            self._release(job["id"])

    def _sleep_until_next_job(self) -> None:
        wait = 1.0                                                 # also notices jobs from other processes
        next_due = self.system.store.jobs.next_due_at()
        if next_due is not None:
            wait = min(wait, max(0.01, (next_due - self.system.clock.now()).total_seconds()))
        with self._cond:
            if not self._stopping.is_set():
                self._cond.wait(wait)

    def _look_after_leases(self, force: bool = False) -> None:
        lease = self.system.settings().job_lease_seconds
        if not force and time.monotonic() - self._last_lease_check < lease / 3:
            return
        self._last_lease_check = time.monotonic()
        now = self.system.clock.now()
        self.system.store.jobs.renew_leases(self.owner, self.running, now, lease)
        for job in self.system.store.jobs.recover_interrupted(now):
            observability.record("job.recovered", "ok" if job["status"] != DEAD else "error", job_id=job["id"],
                                 kind=job["kind"], attempt=job["attempts"], now_status=job["status"])
            self.system.hub.publish("job", job["id"], "recovered", {"kind": job["kind"], "status": job["status"]})
            if job["status"] == DEAD:
                self.system.on_dead(job)
