"""The job queue, kept in SQLite: it survives restarts because it IS a database table.

Life of a job (also in docs/m4-design.md):

    queued --claim--> running --ok--> succeeded
       ^                 |--temporary error--> queued again, later (retry wait doubles each time)
       |                 |--permanent error, or no attempts left--> dead (kept, shown, retried only by hand)
       |                 |--user cancelled--> cancelled
       |                 '--the app stopped (lease ran out)--> queued again ("interrupted" counts as an attempt)
       '--user retries a dead/cancelled job

* Claiming is ONE UPDATE statement ("take the best queued job that is due, if it is still queued"),
  so two workers - even in two processes - can never take the same job.
* A running job holds a lease (lease_until). The worker renews it while the job runs. If the app
  stops, the lease runs out and the job is picked up again: work is done AT LEAST once, so every
  job handler must be safe to run again (they are: stable ids, checkpoints).
* dedupe_key: the same piece of work can be waiting only once (enforced by a unique index on
  queued/running jobs). Enqueueing it again returns the job that is already waiting ("merged").
"""

from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from assistant.redact import redact_text
from assistant.storage.db import Database
from assistant.storage.errors import DataValidationError, NotFoundError
from assistant.storage.models import Job, JobAttempt, JobKindState

QUEUED, RUNNING, SUCCEEDED, DEAD, CANCELLED, DROPPED = "queued", "running", "succeeded", "dead", "cancelled", "dropped"
ACTIVE = (QUEUED, RUNNING)
FINISHED = (SUCCEEDED, DEAD, CANCELLED, DROPPED)
PRIORITIES = {"high": 10, "normal": 50, "low": 90}
MAX_ERROR_CHARS = 500


def _as_dict(row) -> dict:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


def clean_error(error) -> str:
    """Error text that is safe to keep and show: secrets masked, length limited."""
    text = error if isinstance(error, str) else f"{type(error).__name__}: {error}"
    return redact_text(text)[:MAX_ERROR_CHARS]


def retry_delay(job_id: int, attempt: int, base_seconds: float, max_seconds: float) -> timedelta:
    """base x 2^(attempt-1), at most max_seconds, spread by up to +-20 % so that many jobs failing
    together (e.g. a script that is gone) do not all come back at the same second. The spread is
    worked out from the job id, so it is the same every time (tests can check it)."""
    wait = min(max_seconds, base_seconds * 2 ** max(0, attempt - 1))
    spread = 0.8 + ((job_id * 2654435761 + attempt * 40503) % 1000) / 1000 * 0.4
    return timedelta(seconds=min(max_seconds, wait * spread))


class JobStore:
    def __init__(self, db: Database):
        self.db = db

    # ---------------- adding work ----------------

    def enqueue(self, kind: str, payload: dict | None = None, *, now: datetime, run_at: datetime | None = None,
                priority: int = PRIORITIES["normal"], max_attempts: int = 5, dedupe_key: str | None = None,
                schedule_id: str | None = None, note: str | None = None) -> tuple[dict, bool]:
        """Add a job. Returns (job, created). created is False when the same dedupe_key is already
        waiting or running: then that job is returned and nothing new is added."""
        if max_attempts < 1:
            raise DataValidationError("max_attempts must be at least 1")
        if dedupe_key:
            existing = self._active_with_key(dedupe_key)
            if existing:
                return existing, False
        try:
            with self.db.session() as session:
                job = Job(kind=kind, payload=payload or {}, priority=priority, status=QUEUED, attempts=0,
                          max_attempts=max_attempts, run_at=run_at or now, created_at=now, updated_at=now,
                          dedupe_key=dedupe_key, schedule_id=schedule_id, cancel_requested=False, note=note)
                session.add(job)
                session.flush()
                return _as_dict(job), True
        except IntegrityError:                       # another writer added the same key a moment ago
            existing = self._active_with_key(dedupe_key)
            if existing:
                return existing, False
            raise

    def _active_with_key(self, key: str) -> dict | None:
        with self.db.session() as session:
            row = session.scalar(select(Job).where(Job.dedupe_key == key, Job.status.in_(ACTIVE)))
            return _as_dict(row) if row else None

    # ---------------- taking work ----------------

    def claim(self, owner: str, now: datetime, lease_seconds: int, exclude_kinds=()) -> dict | None:
        """Take the most urgent job that is due (smallest priority number, then oldest run_at), or None."""
        paused = select(JobKindState.kind).where(JobKindState.paused.is_(True))
        candidate = (select(Job.id).where(Job.status == QUEUED, Job.run_at <= now, Job.kind.not_in(paused))
                     .order_by(Job.priority, Job.run_at, Job.id).limit(1))
        if exclude_kinds:
            candidate = candidate.where(Job.kind.not_in(list(exclude_kinds)))
        with self.db.session() as session:
            claimed = session.execute(
                update(Job)
                .where(Job.id == candidate.scalar_subquery(), Job.status == QUEUED)
                .values(status=RUNNING, lease_owner=owner, lease_until=now + timedelta(seconds=lease_seconds),
                        started_at=now, updated_at=now, attempts=Job.attempts + 1, note=None)
                .returning(Job.id)
            ).scalar()
            if claimed is None:
                return None
            job = session.get(Job, claimed)
            session.refresh(job)
            session.add(JobAttempt(job_id=job.id, attempt=job.attempts, started_at=now))
            return _as_dict(job)

    def renew_leases(self, owner: str, job_ids, now: datetime, lease_seconds: int) -> int:
        if not job_ids:
            return 0
        with self.db.session() as session:
            return session.execute(
                update(Job).where(Job.id.in_(list(job_ids)), Job.lease_owner == owner, Job.status == RUNNING)
                .values(lease_until=now + timedelta(seconds=lease_seconds))
            ).rowcount

    # ---------------- finishing work ----------------

    def _finish_attempt(self, session, job: Job, now: datetime, outcome: str, error: str | None = None) -> None:
        attempt = session.scalar(select(JobAttempt).where(JobAttempt.job_id == job.id)
                                 .order_by(JobAttempt.attempt.desc()).limit(1))
        if attempt is not None and attempt.finished_at is None:
            attempt.finished_at, attempt.outcome, attempt.error = now, outcome, error
            attempt.duration_ms = (now - attempt.started_at).total_seconds() * 1000

    def _running(self, session, job_id: int, owner: str) -> Job | None:
        """The job, if this owner still holds it (after a lost lease someone else may have it)."""
        job = session.get(Job, job_id)
        if job is None or job.status != RUNNING or job.lease_owner != owner:
            return None
        return job

    def succeed(self, job_id: int, owner: str, now: datetime, result: dict | None = None) -> dict | None:
        with self.db.session() as session:
            job = self._running(session, job_id, owner)
            if job is None:
                return None
            self._finish_attempt(session, job, now, SUCCEEDED)
            job.status, job.finished_at, job.updated_at, job.result = SUCCEEDED, now, now, result
            job.lease_owner = job.lease_until = None
            job.last_error = None
            return _as_dict(job)

    def fail(self, job_id: int, owner: str, now: datetime, error, *, permanent: bool,
             base_seconds: float, max_seconds: float) -> dict | None:
        """A try failed. Temporary errors come back after a wait; permanent ones, or the last allowed
        attempt, make the job dead. Returns the job (look at status and run_at)."""
        text = clean_error(error)
        with self.db.session() as session:
            job = self._running(session, job_id, owner)
            if job is None:
                return None
            job.lease_owner = job.lease_until = None
            job.last_error, job.updated_at = text, now
            if permanent or job.attempts >= job.max_attempts:
                self._finish_attempt(session, job, now, DEAD, text)
                job.status, job.finished_at = DEAD, now
                job.note = ("stopped: this error will not go away by trying again" if permanent else
                            f"stopped after {job.attempts} attempts")
            else:
                self._finish_attempt(session, job, now, "retry", text)
                wait = retry_delay(job.id, job.attempts, base_seconds, max_seconds)
                job.status, job.run_at = QUEUED, now + wait
                job.note = (f"attempt {job.attempts} of {job.max_attempts} failed; "
                            f"next try in {int(wait.total_seconds())} s")
            return _as_dict(job)

    def mark_cancelled(self, job_id: int, owner: str, now: datetime, result: dict | None = None) -> dict | None:
        with self.db.session() as session:
            job = self._running(session, job_id, owner)
            if job is None:
                return None
            self._finish_attempt(session, job, now, CANCELLED)
            job.status, job.finished_at, job.updated_at, job.result = CANCELLED, now, now, result
            job.lease_owner = job.lease_until = None
            job.note = "cancelled by the user while it ran"
            return _as_dict(job)

    def recover_interrupted(self, now: datetime) -> list[dict]:
        """Running jobs whose lease ran out: the app stopped (or hung) while they ran. They go back to
        the queue; the interruption counts as an attempt, so a job that kills the app every time
        ends up dead instead of looping forever."""
        recovered = []
        with self.db.session() as session:
            rows = session.scalars(select(Job).where(Job.status == RUNNING, Job.lease_until < now)).all()
            for job in rows:
                self._finish_attempt(session, job, now, "interrupted", "the app stopped while this job ran")
                job.lease_owner = job.lease_until = None
                job.updated_at = now
                if job.attempts >= job.max_attempts:
                    job.status, job.finished_at = DEAD, now
                    job.last_error = "interrupted every time it ran (the app stopped while it was running)"
                    job.note = f"stopped after {job.attempts} interrupted attempts"
                else:
                    job.status, job.run_at = QUEUED, now
                    job.note = "picked up again: the app stopped while it was running"
                recovered.append(_as_dict(job))
        return recovered

    # ---------------- what the user can do ----------------

    def request_cancel(self, job_id: int, now: datetime) -> dict:
        """Queued: cancelled at once. Running: asked to stop (the job checks between steps)."""
        with self.db.session() as session:
            job = self._get_row(session, job_id)
            if job.status == QUEUED:
                job.status, job.finished_at, job.updated_at = CANCELLED, now, now
                job.note = "cancelled by the user before it started"
            elif job.status == RUNNING:
                job.cancel_requested, job.updated_at = True, now
                job.note = "asked to stop; it will stop at its next step"
            else:
                raise DataValidationError(f"job {job_id} has already finished ({job.status})")
            return _as_dict(job)

    def retry(self, job_id: int, now: datetime) -> dict:
        """Give a dead, cancelled or dropped job a fresh set of attempts."""
        with self.db.session() as session:
            job = self._get_row(session, job_id)
            if job.status not in (DEAD, CANCELLED, DROPPED):
                raise DataValidationError(f"job {job_id} is {job.status}; only dead, cancelled or dropped jobs "
                                          "can be retried")
            if job.dedupe_key and session.scalar(select(Job.id).where(
                    Job.dedupe_key == job.dedupe_key, Job.status.in_(ACTIVE), Job.id != job.id)):
                raise DataValidationError(f"the same work is already waiting in another job")
            job.status, job.attempts, job.run_at, job.updated_at = QUEUED, 0, now, now
            job.finished_at = None
            job.cancel_requested = False
            job.note = "retried by the user"
            return _as_dict(job)

    def is_cancel_requested(self, job_id: int) -> bool:
        with self.db.session() as session:
            return bool(session.scalar(select(Job.cancel_requested).where(Job.id == job_id)))

    def set_progress(self, job_id: int, progress: dict | None = None, checkpoint: dict | None = None) -> None:
        values = {}
        if progress is not None:
            values["progress"] = progress
        if checkpoint is not None:
            values["checkpoint"] = checkpoint
        if values:
            with self.db.session() as session:
                session.execute(update(Job).where(Job.id == job_id).values(**values))

    def drop(self, kind: str, payload: dict, now: datetime, note: str, schedule_id: str | None = None) -> dict:
        """Write down work that was deliberately NOT done (missed while the app was off), with why."""
        with self.db.session() as session:
            job = Job(kind=kind, payload=payload, priority=PRIORITIES["low"], status=DROPPED, attempts=0,
                      max_attempts=1, run_at=now, created_at=now, updated_at=now, finished_at=now,
                      schedule_id=schedule_id, cancel_requested=False, note=note)
            session.add(job)
            session.flush()
            return _as_dict(job)

    # ---------------- reading ----------------

    def _get_row(self, session, job_id: int) -> Job:
        job = session.get(Job, job_id)
        if job is None:
            raise NotFoundError("job", str(job_id))
        return job

    def get(self, job_id: int, with_attempts: bool = False) -> dict:
        with self.db.session() as session:
            job = _as_dict(self._get_row(session, job_id))
            if with_attempts:
                job["attempt_log"] = [_as_dict(a) for a in session.scalars(
                    select(JobAttempt).where(JobAttempt.job_id == job_id).order_by(JobAttempt.attempt))]
            return job

    def list_items(self, status: str | None = None, kind: str | None = None, limit: int = 50,
                   offset: int = 0) -> tuple[list[dict], int]:
        query = select(Job)
        if status:
            query = query.where(Job.status == status)
        if kind:
            query = query.where(Job.kind == kind)
        with self.db.session() as session:
            total = session.scalar(select(func.count()).select_from(query.subquery()))
            rows = session.scalars(query.order_by(Job.id.desc()).limit(limit).offset(offset))
            return [_as_dict(r) for r in rows], total

    def counts(self, now: datetime) -> dict:
        """How many jobs are in each state; 'waiting' = queued but not due yet (e.g. a retry wait)."""
        with self.db.session() as session:
            by_status = dict(session.execute(select(Job.status, func.count()).group_by(Job.status)).all())
            waiting = session.scalar(select(func.count()).where(Job.status == QUEUED, Job.run_at > now))
        counts = {status: by_status.get(status, 0) for status in (*ACTIVE, *FINISHED)}
        counts["due"] = counts[QUEUED] - waiting
        counts["waiting"] = waiting
        return counts

    def next_due_at(self) -> datetime | None:
        with self.db.session() as session:
            return session.scalar(select(func.min(Job.run_at)).where(Job.status == QUEUED))

    # ---------------- pausing kinds ----------------

    def set_paused(self, kind: str, paused: bool, now: datetime) -> None:
        with self.db.session() as session:
            row = session.get(JobKindState, kind)
            if row is None:
                session.add(JobKindState(kind=kind, paused=paused, changed_at=now))
            else:
                row.paused, row.changed_at = paused, now

    def paused_kinds(self) -> set[str]:
        with self.db.session() as session:
            return set(session.scalars(select(JobKindState.kind).where(JobKindState.paused.is_(True))))

    # ---------------- keeping it small ----------------

    def prune(self, before: datetime) -> int:
        """Finished jobs (and their attempts) older than `before` are deleted. Waiting work never is."""
        with self.db.session() as session:
            return session.execute(delete(Job).where(Job.status.in_(FINISHED), Job.finished_at < before)).rowcount
