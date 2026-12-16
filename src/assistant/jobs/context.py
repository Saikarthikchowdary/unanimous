"""What a job handler gets: its payload, the services, a clock, and ways to report progress,
notice a cancel request and remember where it got to (so a restarted job resumes there)."""

import time

from assistant.jobs.kinds import JobCancelled

CHECK_EVERY_SECONDS = 0.2           # how often "was I cancelled?" really asks the database


class JobContext:
    def __init__(self, system, job: dict):
        self.system = system
        self.job = job
        self.id: int = job["id"]
        self.kind: str = job["kind"]
        self.payload: dict = job.get("payload") or {}
        self.attempt: int = job["attempts"]
        self.max_attempts: int = job["max_attempts"]
        self.checkpoint: dict = dict(job.get("checkpoint") or {})
        self._cancel_checked_at = 0.0
        self._cancelled = False
        self._progress_sent_at = 0.0

    @property
    def services(self):
        return self.system.services

    @property
    def store(self):
        return self.system.store

    def now(self):
        return self.system.clock.now()

    @property
    def last_attempt(self) -> bool:
        return self.attempt >= self.max_attempts

    # ---- cancelling ----

    def cancelled(self) -> bool:
        if not self._cancelled and time.monotonic() - self._cancel_checked_at >= CHECK_EVERY_SECONDS:
            self._cancel_checked_at = time.monotonic()
            self._cancelled = self.store.jobs.is_cancel_requested(self.id)
        return self._cancelled

    def stop_if_cancelled(self, result: dict | None = None) -> None:
        if self.cancelled():
            raise JobCancelled(result)

    # ---- progress and resuming ----

    def progress(self, done: int, total: int | None = None, message: str | None = None, force: bool = False):
        """Tell the feed how far the job is. Sent at most 5 times a second, plus the last step."""
        finished = total is not None and done >= total
        if not (force or finished or time.monotonic() - self._progress_sent_at >= 0.2):
            return
        self._progress_sent_at = time.monotonic()
        progress = {"done": done, "total": total, "message": message}
        self.store.jobs.set_progress(self.id, progress=progress)
        self.system.hub.publish("job", self.id, "progress", {"kind": self.kind, **progress})

    def save_checkpoint(self, checkpoint: dict) -> None:
        self.checkpoint = dict(checkpoint)
        self.store.jobs.set_progress(self.id, checkpoint=self.checkpoint)
