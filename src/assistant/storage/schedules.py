"""Schedules (reminders, the daily briefing, maintenance) and notifications (what the user should see).

Working out WHEN a schedule fires lives in assistant/jobs/scheduler.py; this file only stores."""

from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from assistant.storage.db import Database
from assistant.storage.errors import NotFoundError
from assistant.storage.models import Job, Notification, Schedule


def _as_dict(row) -> dict:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


class ScheduleStore:
    def __init__(self, db: Database):
        self.db = db

    def create(self, values: dict, now: datetime) -> dict:
        with self.db.session() as session:
            row = Schedule(**values, created_at=now, updated_at=now)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def get(self, schedule_id: str) -> dict:
        with self.db.session() as session:
            row = session.get(Schedule, schedule_id)
            if row is None:
                raise NotFoundError("schedule", schedule_id)
            return _as_dict(row)

    def list_items(self, kind: str | None = None, enabled: bool | None = None) -> list[dict]:
        query = select(Schedule).order_by(Schedule.next_run_at.is_(None), Schedule.next_run_at, Schedule.id)
        if kind:
            query = query.where(Schedule.kind == kind)
        if enabled is not None:
            query = query.where(Schedule.enabled.is_(enabled))
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    def due(self, now: datetime) -> list[dict]:
        """Enabled schedules whose next run time has come."""
        with self.db.session() as session:
            rows = session.scalars(select(Schedule).where(
                Schedule.enabled.is_(True), Schedule.next_run_at.is_not(None), Schedule.next_run_at <= now)
                .order_by(Schedule.next_run_at))
            return [_as_dict(r) for r in rows]

    def floating(self) -> list[dict]:
        with self.db.session() as session:
            rows = session.scalars(select(Schedule).where(Schedule.enabled.is_(True), Schedule.timezone.is_(None)))
            return [_as_dict(r) for r in rows]

    def update(self, schedule_id: str, values: dict, now: datetime, expected_next_run=None,
               session=None) -> bool:
        """Change a schedule. With expected_next_run, only if nobody moved it in the meantime
        (two schedulers - or a restart - must not both fire the same occurrence)."""
        query = update(Schedule).where(Schedule.id == schedule_id)
        if expected_next_run is not None:
            query = query.where(Schedule.next_run_at == expected_next_run)
        statement = query.values(**values, updated_at=now)
        if session is not None:
            return session.execute(statement).rowcount == 1
        with self.db.session() as own:
            return own.execute(statement).rowcount == 1

    def fire(self, schedule_id: str, expected_next_run, schedule_values: dict, jobs: list[dict],
             now: datetime) -> list[dict] | None:
        """In ONE transaction: move the schedule on and add the jobs for the occurrences that came due.
        Returns the new jobs, or None if another scheduler (or an earlier run) already did it.
        This is what stops a reminder firing twice after a crash or restart."""
        try:
            with self.db.session() as session:
                if not self.update(schedule_id, schedule_values, now, expected_next_run, session=session):
                    return None
                rows = [Job(**{"payload": {}, "priority": 50, "status": "queued", "attempts": 0,
                               "max_attempts": 1, "run_at": now, "created_at": now, "updated_at": now,
                               "cancel_requested": False, "schedule_id": schedule_id, **values}) for values in jobs]
                session.add_all(rows)
                session.flush()
                return [_as_dict(row) for row in rows]
        except IntegrityError:          # the same occurrence is already waiting (dedupe key)
            return None

    def delete(self, schedule_id: str) -> None:
        with self.db.session() as session:
            if session.execute(delete(Schedule).where(Schedule.id == schedule_id)).rowcount == 0:
                raise NotFoundError("schedule", schedule_id)

    def prune_finished(self, before: datetime) -> int:
        """One-off schedules that already fired (nothing left to run) and are older than `before`."""
        with self.db.session() as session:
            return session.execute(delete(Schedule).where(
                Schedule.next_run_at.is_(None), Schedule.rule.is_(None), Schedule.updated_at < before)).rowcount


class NotificationStore:
    def __init__(self, db: Database):
        self.db = db

    def add(self, kind: str, title: str, body: str = "", data: dict | None = None, *, now: datetime,
            due_at: datetime | None = None, late_seconds: int | None = None, schedule_id: str | None = None,
            job_id: int | None = None) -> dict:
        with self.db.session() as session:
            row = Notification(kind=kind, title=title[:300], body=body, data=data or {}, due_at=due_at,
                               late_seconds=late_seconds, schedule_id=schedule_id, job_id=job_id, created_at=now)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def for_job(self, job_id: int, kind: str | None = None) -> dict | None:
        """The notification a job already made (a job may run twice; it must not notify twice)."""
        query = select(Notification).where(Notification.job_id == job_id)
        if kind:
            query = query.where(Notification.kind == kind)
        with self.db.session() as session:
            row = session.scalar(query.limit(1))
            return _as_dict(row) if row else None

    def list_items(self, unread_only: bool = False, kind: str | None = None, since: datetime | None = None,
                   limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        query = select(Notification)
        if unread_only:
            query = query.where(Notification.read_at.is_(None))
        if kind:
            query = query.where(Notification.kind == kind)
        if since is not None:
            query = query.where(Notification.created_at >= since)
        with self.db.session() as session:
            total = session.scalar(select(func.count()).select_from(query.subquery()))
            rows = session.scalars(query.order_by(Notification.id.desc()).limit(limit).offset(offset))
            return [_as_dict(r) for r in rows], total

    def mark_read(self, notification_id: int, now: datetime) -> dict:
        with self.db.session() as session:
            row = session.get(Notification, notification_id)
            if row is None:
                raise NotFoundError("notification", str(notification_id))
            if row.read_at is None:
                row.read_at = now
            return _as_dict(row)

    def prune(self, before: datetime) -> int:
        """Read notifications older than `before`. Unread ones stay until the user has seen them."""
        with self.db.session() as session:
            return session.execute(delete(Notification).where(
                Notification.read_at.is_not(None), Notification.created_at < before)).rowcount
