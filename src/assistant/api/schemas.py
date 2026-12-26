"""What goes in and out of the API. Separate shapes for create, update and read:

* Create: what a caller must/may send to make something new. Unknown fields are refused.
* Update: every field optional; only the fields sent are changed. Fields that may never be empty
  (e.g. a title) refuse an explicit null.
* Read:   what the API sends back, including id, version and timestamps.
"""

from datetime import datetime
from typing import ClassVar, Generic, TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from assistant.domain import Priority, TaskStatus

T = TypeVar("T")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UpdateBase(Strict):
    not_null: ClassVar[set[str]] = set()

    @model_validator(mode="after")
    def _no_nulls(self):
        for name in self.model_fields_set & self.not_null:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self

    def changes(self) -> dict:
        return self.model_dump(exclude_unset=True, mode="python")


class RecordRead(BaseModel):
    id: str
    version: int
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None


class Page(BaseModel, Generic[T]):
    """v2 list answer: the items plus what is needed to fetch the next page."""
    items: list[T]
    count: int
    limit: int
    offset: int
    next_offset: int | None
    total: int | None = Field(default=None, description="tasks and notes: how many match in all")


# ---------- tasks ----------

class TaskCreate(Strict):
    title: str = Field(min_length=1, max_length=500)
    notes: str = ""
    status: TaskStatus = TaskStatus.TODO
    priority: Priority = Priority.NORMAL
    due_at: AwareDatetime | None = None
    project_id: str | None = None


class TaskUpdate(UpdateBase):
    not_null: ClassVar[set[str]] = {"title", "notes", "status", "priority"}
    title: str | None = Field(default=None, min_length=1, max_length=500)
    notes: str | None = None
    status: TaskStatus | None = None
    priority: Priority | None = None
    due_at: AwareDatetime | None = None
    project_id: str | None = None


class TaskRead(RecordRead):
    title: str
    notes: str
    status: TaskStatus
    priority: Priority
    due_at: datetime | None
    completed_at: datetime | None
    project_id: str | None


# ---------- notes ----------

class NoteCreate(Strict):
    title: str = Field(min_length=1, max_length=500)
    body: str = ""
    tags: list[str] = []
    pinned: bool = False
    project_id: str | None = None


class NoteUpdate(UpdateBase):
    not_null: ClassVar[set[str]] = {"title", "body", "tags", "pinned"}
    title: str | None = Field(default=None, min_length=1, max_length=500)
    body: str | None = None
    tags: list[str] | None = None
    pinned: bool | None = None
    project_id: str | None = None


class NoteRead(RecordRead):
    title: str
    body: str
    tags: list[str]
    pinned: bool
    project_id: str | None


# ---------- events ----------

class EventCreate(Strict):
    title: str = Field(min_length=1, max_length=500)
    start_at: AwareDatetime
    end_at: AwareDatetime
    timezone: str | None = Field(default=None, description="IANA name, e.g. Asia/Kolkata. Default: your timezone setting")
    location: str = ""
    recurrence: str | None = Field(default=None, description="RRULE, e.g. FREQ=WEEKLY;BYDAY=MO;COUNT=10")
    project_id: str | None = None


class EventUpdate(UpdateBase):
    not_null: ClassVar[set[str]] = {"title", "start_at", "end_at", "timezone", "location"}
    title: str | None = Field(default=None, min_length=1, max_length=500)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    timezone: str | None = None
    location: str | None = None
    recurrence: str | None = None
    project_id: str | None = None


class EventRead(RecordRead):
    title: str
    start_at: datetime
    end_at: datetime
    timezone: str
    location: str
    recurrence: str | None
    exceptions: dict
    project_id: str | None


class ClashSide(BaseModel):
    event_id: str
    title: str
    occurrence: str
    start_at: datetime
    end_at: datetime


class Clash(BaseModel):
    first: ClashSide
    second: ClashSide
    overlap_minutes: int


class EventSaved(EventRead):
    clashes: list[Clash] = Field(default=[], description="Hint only: other events at the same real time")


class EventSplit(Strict):
    occurrence: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$",
                            description="original local start of the first event to change, YYYY-MM-DDTHH:MM")
    changes: EventUpdate


class EventSplitResult(BaseModel):
    previous: EventRead = Field(description="the old series, now ending before the chosen event")
    series: EventSaved = Field(description="the new series, from the chosen event on")
    dropped_exceptions: list[str] = Field(description="one-off changes that no longer match the new times")


class Occurrence(BaseModel):
    event_id: str
    title: str
    location: str
    start_at: datetime
    end_at: datetime
    start_local: str
    end_local: str
    timezone: str
    recurring: bool
    occurrence: str = Field(description="Original local start, YYYY-MM-DDTHH:MM - the name of this occurrence")
    moved: bool


class OccurrenceMove(Strict):
    start_at: AwareDatetime
    end_at: AwareDatetime


class IcsImport(Strict):
    ics: str = Field(min_length=1, description="The text of a .ics calendar export")


class ImportReport(BaseModel):
    created: int
    already_there: int
    problems: list[str]


# ---------- history ----------

class HistoryEntry(BaseModel):
    version: int
    action: str
    changed_fields: list[str]
    actor: str
    changed_at: datetime
    snapshot: dict


# ---------- files ----------

class WorkspaceInfo(BaseModel):
    name: str
    available: bool
    path: str | None = Field(default=None, description="the folder on this computer (UI M3)")


class WorkspaceAdd(Strict):
    path: str = Field(min_length=1, max_length=1000, description="an absolute folder path on this computer")
    name: str | None = Field(default=None, description="short name; default: the folder's name")


class PathLocate(Strict):
    path: str = Field(min_length=1, max_length=1000)


class PathLocation(BaseModel):
    inside: bool
    workspace: str | None = None
    path: str | None = Field(default=None, description="relative to the workspace")


class FileEntry(BaseModel):
    name: str
    path: str
    type: str
    size: int | None
    modified_at: str


class FileContent(BaseModel):
    workspace: str
    path: str
    content: str
    etag: str
    size: int
    modified_at: str


class FileWrite(Strict):
    content: str


class FileWritten(BaseModel):
    workspace: str
    path: str
    etag: str
    size: int


# ---------- search, time phrases, hooks ----------

class SearchHit(BaseModel):
    kind: str
    id: str
    title: str | None
    snippet: str
    score: float | None = None


class ParsedTime(BaseModel):
    text: str
    understood: bool
    at: datetime | None = None
    all_day: bool | None = None


class HookInfo(BaseModel):
    name: str
    events: list[str]
    timeout_seconds: int


class HookDeliveryRead(BaseModel):
    id: int
    hook: str
    event: str
    payload: dict
    status: str
    exit_code: int | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


# ---------- M4: background jobs ----------

class JobAttemptRead(BaseModel):
    attempt: int
    started_at: datetime
    finished_at: datetime | None
    outcome: str | None
    error: str | None
    duration_ms: float | None


class JobRead(BaseModel):
    id: int
    kind: str
    status: str = Field(description="queued, running, succeeded, dead, cancelled or dropped")
    priority: int
    attempts: int
    max_attempts: int
    run_at: datetime = Field(description="not before this time (later after a failure: the retry wait)")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested: bool
    progress: dict | None
    result: dict | None
    last_error: str | None
    note: str | None = Field(description="why it waits, was dropped or stopped, in plain words")
    schedule_id: str | None
    payload: dict
    attempt_log: list[JobAttemptRead] | None = None


class JobKindRead(BaseModel):
    kind: str
    description: str
    priority: int
    max_attempts: int | None
    concurrency: int | None
    missed_once: str
    missed_repeating: str
    why: str
    paused: bool
    running: int


class CalendarImportStart(Strict):
    workspace: str
    path: str = Field(min_length=1, description="a .ics file inside the workspace")
    pace_ms: int = Field(default=0, ge=0, le=1000, description="slow down on purpose (demonstrations)")


# ---------- M4: reminders, briefing, notifications ----------

class ReminderCreate(Strict):
    title: str = Field(min_length=1, max_length=300)
    at: AwareDatetime | None = Field(default=None, description="when; give this or 'when'")
    when: str | None = Field(default=None, max_length=200, description="words, e.g. 'Monday at 7am'")
    repeat: str | None = Field(default=None, max_length=500, description="RRULE, e.g. FREQ=WEEKLY;BYDAY=MO")
    timezone: str | None = Field(default=None, description="fixed zone (default: the timezone setting)")
    floating: bool = Field(default=False, description="true = follow the timezone setting when travelling")
    note: str = Field(default="", max_length=2000)


class ScheduleRead(BaseModel):
    id: str
    type: str
    kind: str
    title: str
    note: str = ""
    start_local: str
    timezone: str | None
    floating: bool
    zone_now: str
    rule: str | None
    enabled: bool
    next_run_at: datetime | None
    next_run_local: str | None
    last_run_at: datetime | None
    last_occurrence: str | None
    fired_count: int
    created_at: datetime


class ReminderChange(Strict):
    """UI M4: only the fields sent change. repeat: null = stop repeating."""
    title: str | None = Field(default=None, min_length=1, max_length=300)
    at: AwareDatetime | None = None
    when: str | None = Field(default=None, max_length=200)
    repeat: str | None = Field(default=None, max_length=500)
    timezone: str | None = None
    floating: bool | None = None
    note: str | None = Field(default=None, max_length=2000)
    enabled: bool | None = None


class BriefingScheduleSet(Strict):
    time: str = Field(default="07:30", pattern=r"^\d{1,2}:\d{2}$")
    timezone: str | None = Field(default=None, description="leave out = floating (follows you when travelling)")


class NotificationRead(BaseModel):
    id: int
    kind: str
    title: str
    body: str
    data: dict
    due_at: datetime | None
    late_seconds: int | None
    schedule_id: str | None
    job_id: int | None
    created_at: datetime
    read_at: datetime | None


# ---------- M4: uploads ----------

class UploadStart(Strict):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=0, description="total bytes")
    workspace: str
    folder: str = Field(default="", description="folder inside the workspace ('' = its top)")
    sha256: str | None = Field(default=None, description="optional: checked when the last piece arrives")
    action: str = Field(default="store", description="store, or import_calendar (.ics only)")


class UploadRead(BaseModel):
    id: str
    filename: str
    size: int
    received: int
    next_offset: int | None = Field(description="send the next piece from here (null when not receiving)")
    remaining: int
    max_chunk_bytes: int
    status: str = Field(description="receiving, checking, stored, rejected, cancelled or expired")
    workspace: str
    folder: str
    action: str
    detected: str | None
    reason: str | None
    notes: list[str]
    stored_path: str | None
    sha256: str | None
    job_id: int | None
    created_at: datetime
    expires_at: datetime
