"""Database tables. Only the storage package imports this file; everyone else uses DataStore."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, TypeDecorator, text,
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
    # M5 (migration 0005): for assistant replies - which assistant and model, the gateway requests
    # behind it, what it changed (so "undo" and offline reading work), the prompt version.
    data: Mapped[dict | None] = mapped_column(JSON)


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
    # M7: where it came from, how sure, and what happened to it (migration 0007)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    subject: Mapped[str] = mapped_column(String(100), nullable=False, default="", server_default="")
    source_ref: Mapped[str | None] = mapped_column(String(300))       # message / meeting / document it came from
    source_quote: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    confidence_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    valid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    superseded_by: Mapped[str | None] = mapped_column(String(32))
    merged_from: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    flags: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")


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


# ---------------- M5: LLM gateway, usage records, assistants (migration 0005) ----------------

class LLMProvider(Base):
    """A company or service that runs models. The key itself is NEVER stored: only the NAME of the
    environment variable that holds it (e.g. ANTHROPIC_API_KEY)."""

    __tablename__ = "llm_providers"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)          # anthropic / langchain / fake
    package: Mapped[str | None] = mapped_column(String(100))               # python package it needs
    key_env: Mapped[str | None] = mapped_column(String(100))               # env variable with the key
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class LLMModel(Base):
    """One model and its price, in US dollars per million tokens (kept as exact decimal text)."""

    __tablename__ = "llm_models"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)          # what the provider calls it
    provider: Mapped[str] = mapped_column(ForeignKey("llm_providers.name"), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    tier: Mapped[int] = mapped_column(Integer, nullable=False)              # 1 = smallest ... 5 = strongest
    input_price: Mapped[str] = mapped_column(String(20), nullable=False)
    output_price: Mapped[str] = mapped_column(String(20), nullable=False)
    cache_read_price: Mapped[str] = mapped_column(String(20), nullable=False)
    cache_write_price: Mapped[str] = mapped_column(String(20), nullable=False)
    # Some models cost more when the prompt is long: {"above_tokens", "input", "output", "cache_read", "cache_write"}
    long_context: Mapped[dict | None] = mapped_column(JSON)
    context_window: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    price_checked_on: Mapped[str | None] = mapped_column(String(10))        # when the price was last checked
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class LLMState(Base):
    """Small choices the user makes: the default model, a model for one assistant."""

    __tablename__ = "llm_state"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class LLMRequest(Base):
    """One request to the gateway: what went in, what came out, what it cost, and how it ended.
    Every try behind it (retries, fallbacks, failures) is an LLMAttempt."""

    __tablename__ = "llm_requests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(20), nullable=False)          # running / ok / failed
    purpose: Mapped[str] = mapped_column(String(30), nullable=False)         # chat / summary / ...
    assistant: Mapped[str | None] = mapped_column(String(40), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(32), index=True)
    turn_id: Mapped[str | None] = mapped_column(String(32), index=True)      # one user message -> 1+ requests
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    requested_model: Mapped[str] = mapped_column(String(100), nullable=False)
    model_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")   # why this model first
    final_model: Mapped[str | None] = mapped_column(String(100))             # the model that answered
    final_provider: Mapped[str | None] = mapped_column(String(40))
    input: Mapped[dict] = mapped_column(JSON, nullable=False)                # messages and tools (secrets masked)
    output: Mapped[dict | None] = mapped_column(JSON)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[str] = mapped_column(String(30), nullable=False, default="0")   # all attempts together
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_kind: Mapped[str | None] = mapped_column(String(30))
    error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    explanation: Mapped[dict | None] = mapped_column(JSON)                   # what the input was made of


class LLMAttempt(Base):
    """One try on one model. Failed and skipped tries are kept too: they cost time, sometimes money."""

    __tablename__ = "llm_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("llm_requests.id", ondelete="CASCADE"), nullable=False,
                                            index=True)
    n: Mapped[int] = mapped_column(Integer, nullable=False)                  # 1, 2, 3 ... within the request
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")    # why this try happened
    status: Mapped[str] = mapped_column(String(20), nullable=False)          # ok / failed / skipped
    error_kind: Mapped[str | None] = mapped_column(String(30))
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[str] = mapped_column(String(30), nullable=False, default="0")
    prices: Mapped[dict | None] = mapped_column(JSON)                        # prices used (they may change later)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now, index=True)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    waited_ms: Mapped[float | None] = mapped_column(Float)                   # pause before this try


class MessageFeedback(Base):
    """A thumbs up or down on one assistant reply, with an optional reason."""

    __tablename__ = "message_feedback"
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    rating: Mapped[str] = mapped_column(String(10), nullable=False)          # up / down
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class ConversationSummary(Base):
    """The short version of the older part of a long conversation (made once, reused every turn)."""

    __tablename__ = "conversation_summaries"
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"),
                                                 primary_key=True)
    upto_message_id: Mapped[str] = mapped_column(String(32), nullable=False)     # last message it covers
    messages_covered: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(String(100))
    request_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class PromptVersion(Base):
    """Every wording an assistant has worked from, so two wordings can be compared later."""

    __tablename__ = "prompt_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    assistant: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    first_used_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    __table_args__ = (Index("ux_prompt_versions", "assistant", "version", unique=True),)


# ---------------------------------------------------------------- M6: knowledge (documents and passages)

class KnowledgeSource(Base):
    """A folder the user chose to index: a path inside one of their workspaces (the M3 boundary)."""

    __tablename__ = "kb_sources"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    workspace: Mapped[str] = mapped_column(String(40), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False, default="")        # relative to the workspace
    exclude: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # patterns the user ruled out
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    last_indexed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_job_id: Mapped[int | None] = mapped_column(Integer)


class KnowledgeDocument(Base):
    """One file found in a source, whether it could be read or not (then `problem` says why)."""

    __tablename__ = "kb_documents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    source: Mapped[str] = mapped_column(ForeignKey("kb_sources.name", ondelete="CASCADE"), nullable=False,
                                        index=True)
    workspace: Mapped[str] = mapped_column(String(40), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)                   # relative to the workspace
    kind: Mapped[str] = mapped_column(String(10), nullable=False)             # pdf, docx, md, csv ...
    status: Mapped[str] = mapped_column(String(20), nullable=False)           # see knowledge/indexer.py
    problem: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mtime_ns: Mapped[int] = mapped_column(Integer, nullable=False, default=0) # the file's own change time
    file_hash: Mapped[str | None] = mapped_column(String(64), index=True)     # sha256 of the bytes read
    duplicate_of: Mapped[str | None] = mapped_column(String(32))              # same bytes as this document
    version_key: Mapped[str] = mapped_column(Text, nullable=False, default="")  # name without v1/2025/final/copy
    version_label: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    settings_used: Mapped[dict | None] = mapped_column(JSON)                  # chunk size, overlap, model
    indexed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    __table_args__ = (Index("ux_kb_documents_path", "workspace", "path", unique=True),)


class KnowledgeChunk(Base):
    """One passage of a document, with where it is (page, sheet, rows, heading) and its meaning vector."""

    __tablename__ = "kb_chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False,
                                             index=True)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    location: Mapped[str] = mapped_column(Text, nullable=False, default="")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)    # float32, normalised
    dims: Mapped[int] = mapped_column(Integer, nullable=False)
    model: Mapped[str] = mapped_column(String(200), nullable=False)


class KnowledgeConflict(Base):
    """Two documents that say different things about the same subject. Shown, never silently resolved."""

    __tablename__ = "kb_conflicts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chunk_a: Mapped[int] = mapped_column(ForeignKey("kb_chunks.id", ondelete="CASCADE"), nullable=False, index=True)
    chunk_b: Mapped[int] = mapped_column(ForeignKey("kb_chunks.id", ondelete="CASCADE"), nullable=False, index=True)
    statement_a: Mapped[str] = mapped_column(Text, nullable=False)
    statement_b: Mapped[str] = mapped_column(Text, nullable=False)
    values_a: Mapped[list] = mapped_column(JSON, nullable=False)
    values_b: Mapped[list] = mapped_column(JSON, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False, default="")    # the words both statements share
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")   # open / dismissed
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    found_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class KnowledgeEvalRun(Base):
    """One scoring of retrieval on a question set, kept so the next run can say better or worse."""

    __tablename__ = "kb_eval_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now, index=True)
    question_set: Mapped[str] = mapped_column(Text, nullable=False)
    question_set_hash: Mapped[str] = mapped_column(String(20), nullable=False)
    settings_used: Mapped[dict] = mapped_column(JSON, nullable=False)
    scores: Mapped[dict] = mapped_column(JSON, nullable=False)
    results: Mapped[list] = mapped_column(JSON, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False, default="")


class KnowledgeState(Base):
    """Small facts about the index (its generation number: goes up on every change, for caching)."""

    __tablename__ = "kb_state"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)


# ---------------------------------------------------------------- M7: runs, meetings, memory blocks

class WorkflowRun(Base):
    """One run of a multi-step assistant (meeting, presentation, email). Its steps are LangGraph
    checkpoints in data/runs.db, tagged with this id; the outcome is kept here."""

    __tablename__ = "wf_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="new")      # new / replay / branch
    thread_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    parent_run_id: Mapped[str | None] = mapped_column(String(32))
    from_checkpoint_id: Mapped[str | None] = mapped_column(String(64))
    apply: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)         # may it change data?
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    variant: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    input: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    changes: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    output: Mapped[dict | None] = mapped_column(JSON)
    issues: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    progress: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    error_kind: Mapped[str | None] = mapped_column(String(20))            # temporary / permanent
    job_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Meeting(Base):
    """A transcript that was analysed. The id comes from the transcript's content, so analysing the
    same transcript again updates this row instead of adding another."""

    __tablename__ = "meetings"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    held_on: Mapped[str | None] = mapped_column(String(10), index=True)       # YYYY-MM-DD
    series: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    participants: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="pasted")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decisions: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    topics: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    statements: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    run_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class Commitment(Base):
    """A promise made in a meeting ("I'll send the extract"), followed until it is closed."""

    __tablename__ = "commitments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    meeting_id: Mapped[str] = mapped_column(ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False, index=True)
    series: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(String(200), nullable=False)
    said_by: Mapped[str] = mapped_column(String(200), nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    due_phrase: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    mine: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    task_id: Mapped[str | None] = mapped_column(String(32))
    owner_history: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    seen_in: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    closed_in: Mapped[str | None] = mapped_column(String(32))
    closed_quote: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class MemoryBlock(Base):
    """A fact the user told us to forget for good: only a fingerprint is kept, so it is never learned
    again, while its words are gone."""

    __tablename__ = "memory_blocks"
    fingerprint: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)



# ---------------------------------------------------------------- UI M8: safety, control and trust

class TrustState(Base):
    """Small settings kept by the app: the rules, the dry-run switch, dismissed alerts."""

    __tablename__ = "trust_state"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)


class Approval(Base):
    """An action an assistant wanted to take that a rule said must be asked first."""

    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    assistant: Mapped[str] = mapped_column(String(50), nullable=False)
    tool: Mapped[str] = mapped_column(String(50), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    args: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    preview: Mapped[str] = mapped_column(Text, nullable=False)
    asked_by_user: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rule_id: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    rule_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    risk: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    conversation_id: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    result: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AuditEntry(Base):
    """One line of the audit record. Each entry's hash covers its content and the previous hash, so a
    changed or removed entry breaks the chain from there on (Verify finds it)."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now, index=True)
    actor: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    rule: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)


class HiddenItem(Base):
    """A piece of personal information replaced by a label (e.g. [EMAIL_1]) before text left the
    machine. Same item, same label, within one conversation. The value stays on this computer."""

    __tablename__ = "hidden_items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(30), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    unhidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
