"""JobSystem: the one object the rest of the project uses for background work.

    jobs.enqueue("import.calendar", {...})     add work (priority and attempts come from its kind)
    jobs.cancel(id) / jobs.retry(id)            what the user can do
    jobs.pause(kind) / jobs.resume(kind)        hold back a whole kind of work (kept across restarts)
    jobs.start() / jobs.stop()                  workers + scheduler in background threads (assistant serve)
    jobs.run_due()                              tests and demo: run the scheduler and all due jobs now
"""

import logging

from assistant import observability
from assistant.jobs.kinds import Registry
from assistant.jobs.scheduler import Scheduler
from assistant.jobs.worker import WorkerPool
from assistant.services.errors import InvalidInput, NotFound
from assistant.storage import DataValidationError, NotFoundError

logger = logging.getLogger(__name__)


class JobSystem:
    def __init__(self, store, registry: Registry, settings_provider, clock, hub):
        self.store = store
        self.registry = registry
        self.settings = settings_provider
        self.clock = clock
        self.hub = hub
        self.services = None                 # set by build_services (handlers act through the services)
        self.pool = WorkerPool(self)
        self.scheduler = Scheduler(self)
        self._dead_listeners = []

    # ---------------- adding work ----------------

    def enqueue(self, kind: str, payload: dict | None = None, *, run_at=None, priority: int | None = None,
                dedupe_key: str | None = None, note: str | None = None) -> tuple[dict, bool]:
        job_kind = self.registry.get(kind)
        if job_kind is None:
            raise InvalidInput(f"unknown job kind '{kind}'")
        job, created = self.store.jobs.enqueue(
            kind, payload, now=self.clock.now(), run_at=run_at,
            priority=job_kind.priority if priority is None else priority,
            max_attempts=job_kind.max_attempts or self.settings().job_max_attempts,
            dedupe_key=dedupe_key, note=note)
        if created:
            observability.record("job.enqueued", job_id=job["id"], kind=kind, priority=job["priority"],
                                 run_at=job["run_at"].isoformat())
            self.hub.publish("job", job["id"], "queued", {"kind": kind})
            self.wake_workers()
        else:
            observability.record("job.merged", job_id=job["id"], kind=kind, dedupe_key=dedupe_key)
        return job, created

    def wake_workers(self) -> None:
        self.pool.wake()

    # ---------------- what the user can do ----------------

    def get(self, job_id: int) -> dict:
        try:
            return self.store.jobs.get(job_id, with_attempts=True)
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None

    def cancel(self, job_id: int) -> dict:
        try:
            job = self.store.jobs.request_cancel(job_id, self.clock.now())
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None
        except DataValidationError as exc:
            raise InvalidInput(str(exc)) from None
        observability.record("job.cancel_requested", job_id=job_id, kind=job["kind"], now_status=job["status"])
        self.hub.publish("job", job_id, "cancel_requested" if job["status"] == "running" else "cancelled",
                         {"kind": job["kind"]})
        return job

    def retry(self, job_id: int) -> dict:
        try:
            job = self.store.jobs.retry(job_id, self.clock.now())
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None
        except DataValidationError as exc:
            raise InvalidInput(str(exc)) from None
        observability.record("job.retried_by_user", job_id=job_id, kind=job["kind"])
        self.hub.publish("job", job_id, "queued", {"kind": job["kind"], "retried": True})
        self.wake_workers()
        return job

    def _known(self, kind: str) -> None:
        if kind not in self.registry:
            raise NotFound(f"unknown job kind '{kind}'")

    def pause(self, kind: str) -> None:
        self._known(kind)
        self.store.jobs.set_paused(kind, True, self.clock.now())
        observability.record("queue.paused", kind=kind)
        self.hub.publish("queue", kind, "paused")

    def resume(self, kind: str) -> None:
        self._known(kind)
        self.store.jobs.set_paused(kind, False, self.clock.now())
        observability.record("queue.resumed", kind=kind)
        self.hub.publish("queue", kind, "resumed")
        self.wake_workers()

    def describe_kinds(self) -> list[dict]:
        paused = self.store.jobs.paused_kinds()
        running: dict[str, int] = {}
        for job_id in self.pool.running:
            kind = self.pool._active.get(job_id)
            running[kind] = running.get(kind, 0) + 1
        return [{**kind.describe(), "paused": kind.name in paused, "running": running.get(kind.name, 0)}
                for kind in self.registry.all()]

    # ---------------- a job that keeps failing ----------------

    def on_dead(self, job: dict) -> None:
        """Called once when a job becomes dead. Listeners make it visible (a notification, a hook)."""
        for listener in self._dead_listeners:
            try:
                listener(job)
            except Exception:
                logger.exception("a listener for dead job %s failed", job["id"])

    def add_dead_listener(self, listener) -> None:
        self._dead_listeners.append(listener)

    # ---------------- running ----------------

    def start(self) -> None:
        self.pool.start()
        self.scheduler.start()
        observability.record("jobs.started", workers=self.settings().job_workers, owner=self.pool.owner)

    def stop(self, timeout: float = 10.0) -> None:
        self.scheduler.stop()
        self.pool.stop(timeout)

    def run_now(self, kind: str) -> int:
        """The CLI (M6 indexing): pick up interrupted jobs of this kind, then run its due jobs here and now."""
        self.pool._look_after_leases(force=True)
        return self.pool.run_until_idle(only_kind=kind)

    def run_due(self, max_jobs: int = 10_000) -> int:
        """Tests and the demonstration: fire due schedules, recover interrupted jobs, run what is due."""
        self.pool._look_after_leases(force=True)
        self.scheduler.tick()
        return self.pool.run_until_idle(max_jobs)
