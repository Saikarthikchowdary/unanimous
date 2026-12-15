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
