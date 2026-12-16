"""Database tables. Only the storage package imports this file; everyone else uses DataStore."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, TypeDecorator, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from assistant.domain import new_id, utc_now


class UTCDateTime(TypeDecorator):
    """Accepts only timezone-aware datetimes, stores them as UTC, returns them as UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("refusing to store a datetime without a time zone")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return None if value is None else value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    pass


class VersionedRecord:
    """Columns every user-editable record has: id, version, timestamps and soft-delete marker."""

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    @declared_attr.directive
    def __mapper_args__(cls):
        # SQLAlchemy adds "WHERE version = <the version we read>" to every UPDATE and bumps it.
        # If another writer changed the row in between, the UPDATE matches nothing and fails.
        return {"version_id_col": cls.__table__.c.version}


class Project(VersionedRecord, Base):
    __tablename__ = "projects"
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Task(VersionedRecord, Base):
    __tablename__ = "tasks"
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="todo")
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)      # added in migration 0002


class Event(VersionedRecord, Base):
    __tablename__ = "events"
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    start_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    location: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    recurrence: Mapped[str | None] = mapped_column(Text)                    # RRULE text, used from M3
    # One-off changes to single occurrences of a repeating event (added in migration 0003).
    # Key = the occurrence's ORIGINAL local start "YYYY-MM-DDTHH:MM" in the event's time zone.
    # Value = {"cancelled": true}  or  {"start_at": "...", "end_at": "..."} (moved).
    exceptions: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class Note(VersionedRecord, Base):
    __tablename__ = "notes"
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Conversation(VersionedRecord, Base):
    __tablename__ = "conversations"
    title: Mapped[str] = mapped_column(String(500), nullable=False, default="New conversation")
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Updated when a message is added, without creating a new version of the conversation.
    last_activity_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class Message(Base):
    """Messages are append-only: never edited, so they have no version or history."""

    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class Workflow(VersionedRecord, Base):
    __tablename__ = "workflows"
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    definition: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Memory(VersionedRecord, Base):
    __tablename__ = "memories"
    content: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, default="fact")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="user")
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), index=True
    )
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class RecordHistory(Base):
    """One row per change: a full snapshot of the record right after the change."""

    __tablename__ = "record_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)        # create/update/delete/restore
    changed_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    actor: Mapped[str] = mapped_column(String(50), nullable=False, default="user")
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    __table_args__ = (Index("ix_history_entity", "entity_type", "entity_id", "version", unique=True),)


class IdempotencyRecord(Base):
    """A write request that carried an Idempotency-Key, and the answer it got (migration 0003).
    A retry with the same key gets the same answer instead of doing the work twice."""

    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)          # in_progress / done
    status_code: Mapped[int | None] = mapped_column(Integer)
    response: Mapped[dict | None] = mapped_column(JSON)                     # {"body": ..., "headers": {...}}
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now, index=True)


class HookDelivery(Base):
    """What each local script was told, and whether it worked (migration 0003)."""

    __tablename__ = "hook_deliveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hook: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    event: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)         # pending / delivered / failed
    exit_code: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


# ---------------- M4: background jobs, schedules, notifications, uploads (migration 0004) ----------------

class Job(Base):
    """One piece of background work. The queue IS this table, so it survives restarts.

    status: queued -> running -> succeeded | dead | cancelled   (or dropped, for missed scheduled work)
    A failed attempt puts the job back to "queued" with a later run_at (the retry wait).
    """

    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=50)     # smaller = sooner
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    run_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)          # not before this time
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    lease_owner: Mapped[str | None] = mapped_column(String(80))
    lease_until: Mapped[datetime | None] = mapped_column(UTCDateTime)              # running, and alive until
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    schedule_id: Mapped[str | None] = mapped_column(String(32), index=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    progress: Mapped[dict | None] = mapped_column(JSON)                            # {"done", "total", "message"}
    checkpoint: Mapped[dict | None] = mapped_column(JSON)                          # where to resume
    result: Mapped[dict | None] = mapped_column(JSON)
    last_error: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)                                 # why it waits / was dropped

    __table_args__ = (
        Index("ix_jobs_claim", "status", "priority", "run_at"),
        # The same piece of work (e.g. one occurrence of a schedule) can be waiting only once.
        Index("ux_jobs_dedupe_active", "dedupe_key", unique=True,
              sqlite_where=text("status IN ('queued', 'running')")),
    )


class JobAttempt(Base):
    """Every try of a job, with its outcome: answers "why does this keep failing?"."""

    __tablename__ = "job_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    outcome: Mapped[str | None] = mapped_column(String(20))      # succeeded/retry/dead/cancelled/interrupted
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[float | None] = mapped_column(Float)


class JobKindState(Base):
    """Kinds of job the user has paused (kept across restarts)."""

    __tablename__ = "job_kinds"
    kind: Mapped[str] = mapped_column(String(50), primary_key=True)
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class Schedule(Base):
    """Work that should happen at a time, once or repeatedly (reminders, the daily briefing...).

    start_local is a wall-clock time ("2026-03-02T07:30"); timezone None means "floating": it follows
    the timezone setting, so a 7:30 briefing stays at 7:30 where the user is (gap log).
    """

    __tablename__ = "schedules"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    start_local: Mapped[str] = mapped_column(String(16), nullable=False)
    timezone: Mapped[str | None] = mapped_column(String(64))
    rule: Mapped[str | None] = mapped_column(String(500))                       # RRULE text, None = once
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)   # None = nothing left
    zone_used: Mapped[str | None] = mapped_column(String(64))                   # zone next_run_at was worked out in
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_occurrence: Mapped[str | None] = mapped_column(String(16))
    fired_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class Notification(Base):
    """Something the assistant wants the user to see: a reminder, a briefing, a job that keeps failing."""

    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    late_seconds: Mapped[int | None] = mapped_column(Integer)                   # > 0: delivered late
    schedule_id: Mapped[str | None] = mapped_column(String(32), index=True)
    job_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now, index=True)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Upload(Base):
    """A file being sent in pieces. It stays outside every workspace until its content was checked."""

    __tablename__ = "uploads"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64))                      # what the sender says it is
    workspace: Mapped[str] = mapped_column(String(40), nullable=False)
    folder: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(30), nullable=False, default="store")
    status: Mapped[str] = mapped_column(String(20), nullable=False)             # receiving/checking/stored/
    detected: Mapped[str | None] = mapped_column(String(30))                    #   rejected/cancelled/expired
    reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    stored_path: Mapped[str | None] = mapped_column(String(1000))
    job_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)


# Tables whose changes are counted (M4 caching). The counter is kept by the database itself
# (triggers, migration 0004), so a change made by any process - API, jobs, the CLI - counts.
COUNTED_TABLES = ("events", "tasks", "notes", "jobs", "schedules", "notifications", "uploads")


class TableVersion(Base):
    """One row per counted table: `version` goes up by one on every insert, update and delete."""

    __tablename__ = "table_versions"
    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
